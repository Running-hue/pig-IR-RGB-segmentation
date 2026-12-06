"""Calibrated RGB support for infrared masks and automatic quality checks."""
from functools import lru_cache

from .core import cv2, np
from .geometry import camera, normalized_rays

VERSION = 'sam2-auto-review-v1'


@lru_cache(maxsize=8)
def _native_rays(shape, matrix_values, distortion_values):
    y, x = np.indices(shape, dtype=np.int32)
    return normalized_rays(np.column_stack((x.ravel(), y.ravel())),
                           np.asarray(matrix_values).reshape(3, 3), np.asarray(distortion_values))


def project_rgb_support(depth, ir_geometry, rgb_geometry, extrinsics, rgb_mask, rgb_valid):
    """Sample the aligned RGB mask at visible 3D points from the native depth grid."""
    good = np.isfinite(depth) & (depth > 0)
    z = depth[good].astype(np.float64)
    if not len(z):
        return np.zeros(depth.shape, bool), good
    rays = _native_rays(depth.shape, tuple(np.ravel(ir_geometry['camera_matrix'])),
                        tuple(ir_geometry['distortion_coefficients_opencv']))[good.ravel()]
    xyz = np.column_stack((rays * z[:, None], z))
    rotation = np.asarray(extrinsics['rotation_row_major'], np.float64).reshape(3, 3)
    translation = np.asarray(extrinsics['translation_mm'], np.float64)
    orthogonal = np.allclose(rotation.T @ rotation, np.eye(3), atol=1e-4)
    if not orthogonal or not np.isclose(np.linalg.det(rotation), 1, atol=1e-4) or not np.isfinite(translation).all():
        raise ValueError('深度到彩色相机的旋转矩阵无效')
    xyz = xyz @ rotation.T + translation
    matrix, distortion, (width, height) = camera(rgb_geometry['depth_profile'])
    if np.any(distortion):
        pixels, _ = cv2.projectPoints(xyz, np.zeros(3), np.zeros(3), matrix, distortion)
        pixels = pixels.reshape(-1, 2)
    else:
        with np.errstate(divide='ignore', invalid='ignore'):
            pixels = xyz[:, :2] / xyz[:, 2:] * matrix.diagonal()[:2] + matrix[:2, 2]
    inside = (np.isfinite(pixels).all(axis=1) & (xyz[:, 2] > 0) &
              (pixels[:, 0] >= 0) & (pixels[:, 0] <= width - 1) &
              (pixels[:, 1] >= 0) & (pixels[:, 1] <= height - 1))
    x, y = np.rint(pixels[inside]).astype(np.intp).T
    flat = np.flatnonzero(good)[inside]
    depth_in_color = xyz[inside, 2]
    nearest = np.full((height, width), np.inf)
    np.minimum.at(nearest, (y, x), depth_in_color)
    visible = rgb_valid[y, x] & (depth_in_color <= nearest[y, x] + 15)
    known = np.zeros(depth.shape, bool)
    positive = np.zeros_like(known)
    known.flat[flat[visible]] = True
    positive.flat[flat[visible]] = rgb_mask[y[visible], x[visible]] > 0
    return positive, known


def overlap(a, b):
    union = np.count_nonzero(a | b)
    return float(np.count_nonzero(a & b) / union) if union else 0.0


def refine_stereo_ir(mask, depth, ir_geometry, rgb_geometry, extrinsics, rgb_mask, rgb_valid):
    """Only replace a disagreeing IR mask when RGB covers most of its area."""
    positive, known = project_rgb_support(depth, ir_geometry, rgb_geometry, extrinsics, rgb_mask, rgb_valid)
    original = mask > 0
    coverage = float((original & known).sum() / max(1, original.sum()))
    agreement = overlap(original & known, positive)
    support = {'coverage': coverage, 'agreement': agreement, 'applied': False}
    if coverage < .65 or not positive.any() or agreement >= .94:
        return mask, support

    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    projected = cv2.morphologyEx(positive.astype(np.uint8), cv2.MORPH_CLOSE, kernel) > 0
    candidate = projected | (original & ~known)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(candidate.astype(np.uint8), connectivity=8)
    # Keep the component with most projected foreground even if IR predicted another object.
    counts = np.bincount(labels[positive], minlength=len(stats))
    counts[0] = 0
    component = labels == counts.argmax()
    proposed_area = float(component.mean())
    if not .04 <= proposed_area <= .65 or np.count_nonzero(component & positive) < .9 * positive.sum():
        support['error'] = 'RGB 投影候选不完整'
        return mask, support
    support['applied'] = True
    return component.astype(np.uint8) * 255, support


def quality_score(info):
    score = info.get('predicted_quality')
    return float(score) if isinstance(score, (float, int)) and np.isfinite(score) else None


def screen_mask(mask, stats, geometry, info, camera_type, support=None):
    """Decide whether a saved mask is usable for the current point-cloud workflow."""
    foreground = mask > 0
    edges = (foreground[0], foreground[-1], foreground[:, 0], foreground[:, -1])
    edge_fraction = max(float(edge.mean()) for edge in edges)
    score = quality_score(info)
    rgb_confirmed = bool(support and not support.get('error') and support['coverage'] >= .80
                         and support['agreement'] >= .96 and support.get('rgb_quality', 0) >= .95)
    if support and support['applied']:
        score = support.get('rgb_quality')
    area = stats['area_ratio']
    depth_ratio = stats['valid_depth_ratio']
    reasons = []
    if area < .01 or area > .85:
        decision = 'reject'
        reasons.append('掩码面积明显异常')
    elif geometry.get('pointcloud_ready') and depth_ratio == 0:
        decision = 'reject'
        reasons.append('掩码内没有有效深度')
    else:
        if camera_type not in {'itof', 'stereo'}:
            reasons.append('相机类型未经本批数据验证')
        if geometry.get('status') != 'verified' or not geometry.get('pointcloud_ready'):
            reasons.append('缺少可验证的点云坐标或深度')
        if geometry.get('warnings') and geometry['input_mode'] == 'infrared':
            reasons.extend(geometry['warnings'])
        if not .06 <= area <= .55:
            reasons.append('掩码面积偏离有效范围')
        if depth_ratio is None or depth_ratio < .70:
            reasons.append('有效深度比例不足 70%')
        if (score is None or score < .85) and not rgb_confirmed:
            reasons.append('SAM 质量分不足')
        if stats['components'] > 1:
            reasons.append('掩码包含多个分离区域')
        if edge_fraction > .10:
            reasons.append('掩码明显接触图像边缘')
        target=info.get('itof_target')
        if camera_type=='itof' and target and target.get('status')!='consistent':
            reasons.append('中央目标多种自动提示结果不一致，自动重试后仍需复核')
        if support:
            if support.get('error'):
                reasons.append(support['error'])
            elif support['coverage'] < .75:
                reasons.append('可用于比对的 RGB 投影不足')
            elif support['agreement'] < .80:
                reasons.append('红外与 RGB 掩码差异较大')
        decision = 'unsure' if reasons else 'keep'
    if not reasons:
        reasons.append('通过掩码面积、连通性、深度和图像边缘检查')
        if rgb_confirmed:
            reasons.append('同帧 RGB 投影与红外掩码高度一致')
    return {'version': VERSION, 'decision': decision, 'reasons': reasons, 'sam_quality': score,
            'edge_fraction': edge_fraction, 'rgb_support': support,
            'mask_file': 'trunk_mask_draft.png' if decision == 'keep' else None}
