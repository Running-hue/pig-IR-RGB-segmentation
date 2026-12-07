"""Bounded automatic retries for one central iToF target, without clipping to depth."""
from .core import np, cv2, auto_segment, central_component
from .sam_backend import default_prompts, prompt_component
from .auto_review import overlap, quality_score

VERSION = 'itof-central-target-v3'
AGREEMENT = .94


def make_seed(gray, depth):
    try:
        return auto_segment(gray,depth), None
    except (ValueError, cv2.error) as error:
        # A failed GrabCut initialization must not prevent SAM from trying.
        _,bright=cv2.threshold(gray,0,1,cv2.THRESH_BINARY+cv2.THRESH_OTSU)
        try:
            seed=central_component(bright)*255
        except ValueError:
            h,w=gray.shape;y,x=np.indices((h,w))
            seed=((((x-w*.55)/(w*.28))**2+((y-h*.5)/(h*.15))**2<1)&(gray>0)).astype(np.uint8)*255
        if not seed.any():
            raise ValueError('没有有效红外目标区域，无法自动初始化') from error
        return seed, str(error)


def target_prompts(seed):
    """Use separated points in the thick, connected central body core only."""
    distance=cv2.distanceTransform((seed>0).astype(np.uint8),cv2.DIST_L2,5)
    h,w=seed.shape;y,x=np.indices((h,w))
    weight=.35+.65*np.exp(-(((x/w-.55)/.35)**2+((y/h-.5)/.3)**2))
    anchor_y,anchor_x=np.unravel_index(np.argmax(distance*weight),seed.shape)
    if distance[anchor_y,anchor_x]<=0:
        raise ValueError('候选为空，无法生成目标提示')
    # A narrower core separates touching neighboring pigs before checking recall.
    thick=distance>=distance[anchor_y,anchor_x]*.65
    _,labels=cv2.connectedComponents(thick.astype(np.uint8),8)
    core=labels==labels[anchor_y,anchor_x]
    ys,xs=np.nonzero(core);points=[[int(anchor_x),int(anchor_y)]]
    for fraction in [.2,.8]:
        target=np.quantile(xs,fraction)
        band=np.abs(np.arange(w)-target)<=max(3,(xs.max()-xs.min())*.08)
        weighted=distance*core*band[None,:]
        if not weighted.any():continue
        py,px=np.unravel_index(weighted.argmax(),seed.shape)
        point=[int(px),int(py)]
        if point not in points:points.append(point)
    return {'points':points,'labels':[1]*len(points),'box':None},core


def depth_target(seed, depth):
    """Locate a central near-depth surface; never use depth to cut the mask.

    Other large surfaces may provide negative hints only when separated across
    the central surface's short axis. Longitudinal fragments may be the same pig.
    """
    if depth is None or depth.shape != seed.shape:return None
    h,w=seed.shape;y,x=np.indices(seed.shape)
    valid=np.isfinite(depth)&(depth>0)
    region=(((x/w-.55)/.20)**2+((y/h-.50)/.14)**2<1)&(seed>0)
    values=depth[valid&region]
    if len(values)<max(100,int(region.sum()*.80)):return None
    lo,hi=np.percentile(values,[10,40])
    ceiling=float(lo+max(60,min(140,(hi-lo)*1.5)))
    size=max(3,round(min(h,w)*.012))|1
    surface=(valid&(depth<=ceiling)&(seed>0)).astype(np.uint8)
    surface=cv2.morphologyEx(surface,cv2.MORPH_OPEN,
                             cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(size,size)))
    n,labels,stats,_=cv2.connectedComponentsWithStats(surface,8)
    weight=np.exp(-(((x/w-.55)/.22)**2+((y/h-.50)/.16)**2))
    scores=np.bincount(labels.ravel(),weights=weight.ravel(),minlength=n);scores[0]=0
    for j in range(1,n):
        if stats[j,cv2.CC_STAT_AREA]<h*w*.005:scores[j]=0
    if not scores.any():return None
    label=int(scores.argmax());selected=labels==label
    prompts,core=target_prompts(selected.astype(np.uint8)*255)
    ax,ay=prompts['points'][0]
    if not region[ay,ax] or core.sum()<h*w*.001:return None
    yy,xx=np.nonzero(selected);coordinates=np.column_stack((xx,yy))
    eigenvalues,eigenvectors=np.linalg.eigh(np.cov(coordinates.T))
    # Near-circular patches do not provide a reliable cross-body direction.
    exclusions=[];neighbors=[]
    if eigenvalues[1]>eigenvalues[0]*1.8:
        short_axis=eigenvectors[:,0];projection=coordinates@short_axis
        low,high=np.percentile(projection,[1,99]);margin=max(8,min(h,w)*.035)
        for j in range(1,n):
            if j==label or stats[j,cv2.CC_STAT_AREA]<h*w*.012:continue
            other=labels==j
            distance=cv2.distanceTransform(other.astype(np.uint8),cv2.DIST_L2,5)
            py,px=np.unravel_index(distance.argmax(),distance.shape)
            if distance[py,px]<min(h,w)*.02:continue
            other_core=distance>=distance[py,px]*.65
            oy,ox=np.nonzero(other_core);positions=np.column_stack((ox,oy))@short_axis
            outside=(positions<low-margin)|(positions>high+margin)
            if float(outside.mean())<.95:continue
            neighbors.append((int(other_core.sum()),[int(px),int(py)],other_core))
        for _,point,other_core in sorted(neighbors,key=lambda item:item[0],reverse=True)[:2]:
            prompts['points'].append(point);prompts['labels'].append(0);exclusions.append(other_core)
    return prompts,core,exclusions,{'status':'used','ceiling_mm':ceiling,
        'valid_central_ratio':float(len(values)/max(1,region.sum())),
        'surface_area_ratio':float(selected.mean()),'core_area_ratio':float(core.mean()),
        'background_points':[p for p,l in zip(prompts['points'],prompts['labels']) if l==0],
        'note':'深度只定位提示及分离表面，不裁切无深度轮廓；分离表面数不是猪只数量'}


def body_envelope(seed, core):
    """Estimate the body's cross-axis extent from its central longitudinal band."""
    yy,xx=np.nonzero(core)
    if len(xx)<3:return None
    coordinates=np.column_stack((xx,yy))
    eigenvalues,eigenvectors=np.linalg.eigh(np.cov(coordinates.T))
    if eigenvalues[1]<=eigenvalues[0]*1.8:return None
    short_axis=eigenvectors[:,0];long_axis=eigenvectors[:,1]
    along=coordinates@long_axis
    low,high=np.percentile(along,[10,90])
    y,x=np.indices(seed.shape)
    longitudinal=x*long_axis[0]+y*long_axis[1]
    lateral=x*short_axis[0]+y*short_axis[1]
    band=(seed>0)&(longitudinal>=low)&(longitudinal<=high)
    if band.sum()<100:return None
    bottom,top=np.percentile(lateral[band],[2,98])
    width=float(top-bottom)
    if width<min(seed.shape)*.04:return None
    margin=max(8,width*.12)
    outside=(lateral<bottom-margin)|(lateral>top+margin)
    return outside


def lateral_negatives(mask, seed, outside):
    """Probe substantial lateral lobes outside the seed, leaving the ends free."""
    if outside is None:return []
    size=max(3,round(min(seed.shape)*.025))|1
    support=cv2.dilate((seed>0).astype(np.uint8),
                       cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(size,size)))>0
    inside_distance=cv2.distanceTransform((seed>0).astype(np.uint8),cv2.DIST_L2,5)
    outside_distance=cv2.distanceTransform((seed==0).astype(np.uint8),cv2.DIST_L2,5)
    # Small ears and a missing head in the seed are not evidence of another pig.
    separation=max(8,float(inside_distance.max())*.9)
    extra=((mask>0)&outside&~support).astype(np.uint8)
    count,labels,stats,_=cv2.connectedComponentsWithStats(extra,8)
    regions=[]
    for label in range(1,count):
        if stats[label,cv2.CC_STAT_AREA]<seed.size*.002:continue
        region=labels==label
        distance=cv2.distanceTransform(region.astype(np.uint8),cv2.DIST_L2,5)
        py,px=np.unravel_index(distance.argmax(),distance.shape)
        if distance[py,px]<max(4,min(seed.shape)*.01):continue
        if outside_distance[py,px]<separation:continue
        regions.append((int(region.sum()),[int(px),int(py)],distance>=distance[py,px]*.65))
    return sorted(regions,key=lambda item:item[0],reverse=True)[:2]


def metrics(mask, info, core, anchor, exclusions=(), outside=None, seed=None):
    foreground=mask>0
    area=float(foreground.mean())
    coverage=float((foreground&core).sum()/max(1,core.sum()))
    quality=quality_score(info)
    hit=bool(foreground[anchor[1],anchor[0]])
    leakage=max((float((foreground&excluded).sum()/max(1,excluded.sum())) for excluded in exclusions),default=None)
    lateral=float((foreground&outside).sum()/max(1,foreground.sum())) if outside is not None else None
    return {'quality':quality,'area':area,'core_coverage':coverage,'anchor_retained':hit,
            'neighbor_core_overlap':leakage,'lateral_excess_ratio':lateral,
            'seed_iou':overlap(foreground,seed>0) if seed is not None else None,
            'plausible':bool(.04<=area<=.65 and coverage>=.85 and hit and (leakage is None or leakage<=.10))}


def best_supported(candidates, indices):
    """Allow small seed boundary errors before using SAM quality to break ties."""
    lateral=min((candidates[i]['metrics'].get('lateral_excess_ratio') or 0) for i in indices)
    indices=[i for i in indices
             if (candidates[i]['metrics'].get('lateral_excess_ratio') or 0)<=lateral+.02]
    supported=max((candidates[i]['metrics'].get('seed_iou') or 0) for i in indices)
    similar=[i for i in indices
             if (candidates[i]['metrics'].get('seed_iou') or 0)>=supported-.02]
    return max(similar,key=lambda i:candidates[i]['metrics']['quality'] or 0)


def choose(candidates):
    """Select a complete central target before comparing model quality scores."""
    eligible=[]
    for index,item in enumerate(candidates):
        peers=[overlap(item['mask']>0,other['mask']>0) for j,other in enumerate(candidates)
               if j!=index and other['metrics']['plausible']]
        item['agreement']=max(peers,default=0.)
        if item['metrics']['plausible'] and item['agreement']>=AGREEMENT:eligible.append(index)
    plausible=[i for i,c in enumerate(candidates) if c['metrics']['plausible']]
    supported=best_supported(candidates,plausible) if plausible else None
    if eligible:
        best=best_supported(candidates,eligible)
        if ((candidates[supported]['metrics'].get('seed_iou') or 0)>
                (candidates[best]['metrics'].get('seed_iou') or 0)+.02):
            return supported,False
        support=candidates[best]['metrics'].get('seed_iou') or 0
        if (0 in eligible and (candidates[0]['metrics']['quality'] or 0)>=.95
                and (candidates[0]['metrics'].get('seed_iou') or 0)>=support-.02):return 0,True
        if (0 in eligible and (candidates[best]['metrics']['quality'] or 0)<(candidates[0]['metrics']['quality'] or 0)+.02
                and (candidates[0]['metrics'].get('seed_iou') or 0)>=support-.02):
            return 0,True
        return best,True
    if plausible:return best_supported(candidates,plausible),False
    pool=plausible or list(range(len(candidates)))
    return max(pool,key=lambda i:(
        candidates[i]['metrics']['anchor_retained'],
        min(1.,candidates[i]['metrics']['core_coverage']/.85),
        .04<=candidates[i]['metrics']['area']<=.65,
        -(candidates[i]['metrics']['neighbor_core_overlap'] or 0),
        -(candidates[i]['metrics'].get('lateral_excess_ratio') or 0),
        candidates[i]['metrics']['quality'] or 0)),False


def trim_thin_appendage(mask, anchor=None):
    """Remove one long thin appendage outside the thick body. A short tail stays."""
    foreground=mask>0
    if int(foreground.sum())<500:return mask,0
    distance=cv2.distanceTransform(foreground.astype(np.uint8),cv2.DIST_C,3)
    radius=float(distance.max())
    if radius<8:return mask,0
    thickness=max(8,int(round(radius*.16)))
    core=distance>=thickness
    if not core.any():return mask,0
    kernel=cv2.getStructuringElement(cv2.MORPH_RECT,(thickness*2+1,thickness*2+1))
    cover=cv2.dilate(core.astype(np.uint8),kernel)>0
    extra=(foreground&~cover).astype(np.uint8)
    count,labels,stats,_=cv2.connectedComponentsWithStats(extra,4)
    limit=int(thickness*2.2)
    drop=np.zeros(foreground.shape,bool)
    for label in range(1,count):
        area=int(stats[label,cv2.CC_STAT_AREA])
        width=int(stats[label,cv2.CC_STAT_WIDTH])
        height=int(stats[label,cv2.CC_STAT_HEIGHT])
        long=max(width,height);short=min(width,height)
        # A rear hook near the accepted outline is shorter and thicker than the pig_452 bar.
        if area<400 or long<70 or short>limit or long<short*3:continue
        region=labels==label
        if anchor is not None and 0<=anchor[1]<mask.shape[0] and 0<=anchor[0]<mask.shape[1] and region[anchor[1],anchor[0]]:
            continue
        drop|=region
    if not drop.any():return mask,0
    trimmed=mask.copy();trimmed[drop]=0
    return trimmed,int(drop.sum())


def infer_target(model, gray, seed, key, valid=None, seed_error=None, depth=None):
    evidence=depth_target(seed,depth)
    if evidence:
        prompts,core,exclusions,depth_info=evidence
    else:
        prompts,core=target_prompts(seed);exclusions=[]
        depth_info={'status':'unavailable','note':'没有可靠的中央深度表面，保留红外提示流程'}
    anchor=prompts['points'][0]
    outside=body_envelope(seed,core)
    candidates=[];attempts=[];errors=[]

    def attempt(strategy, prompt, **kwargs):
        try:
            mask,info=model.predict(gray,prompt,key=key,**kwargs)
            raw=model.last_raw_mask.copy();mask=mask.copy()
            if valid is not None:mask[~valid]=0
            info={**info,'automatic_strategy':strategy}
            item={'mask':mask,'info':info,'raw':raw,'metrics':metrics(mask,info,core,anchor,exclusions,outside,seed)}
            candidates.append(item);attempts.append({'info':info,'raw':raw,'mask':mask})
        except (ValueError,RuntimeError,cv2.error) as error:
            errors.append({'strategy':strategy,'error':str(error)})

    attempt('original_point',default_prompts(seed))
    attempt('depth_body_points' if evidence else 'central_body_points',prompts)
    if not candidates:
        raise ValueError('自动目标分割失败：'+'；'.join(e['error'] for e in errors))
    probes=lateral_negatives(candidates[0]['mask'],seed,outside)
    for _,point,excluded in probes:
        prompts['points'].append(point);prompts['labels'].append(0);exclusions.append(excluded)
    if probes:
        for candidate in candidates:
            candidate['metrics']=metrics(candidate['mask'],candidate['info'],core,anchor,exclusions,outside,seed)
        attempt('lateral_negative_points',prompts)
    selected,consistent=choose(candidates)
    if not (consistent and selected==0 and candidates[0]['metrics']['quality']>=.95):
        if getattr(model,'supports_multimask',False):
            def select_mask(masks,scores):
                options=[]
                for raw,score in zip(masks,scores):
                    mask=prompt_component((raw>0).astype(np.uint8)*255,multimask_prompts)
                    if valid is not None:mask[~valid]=0
                    measure=metrics(mask,{'predicted_quality':float(score)},core,anchor,exclusions,outside,seed)
                    options.append({'mask':mask,'metrics':measure})
                return choose(options)[0]
            negatives=[p for p,l in zip(prompts['points'],prompts['labels']) if l==0]
            multimask_prompts={'points':[anchor]+negatives,'labels':[1]+[0]*len(negatives),'box':None}
            attempt('point_multimask',multimask_prompts,
                    multimask_output=True,candidate_selector=select_mask)
            selected,consistent=choose(candidates)
        if not consistent or (candidates[selected]['metrics']['quality'] or 0)<.95:
            reference=candidates[selected]['mask']>0 if candidates[selected]['metrics']['plausible'] else seed>0
            ys,xs=np.nonzero(reference)
            if len(xs):
                h,w=gray.shape
                margin_x=max(8,round(w*.065));margin_y=max(8,round(h*.025))
                positives=[p for p,l in zip(prompts['points'],prompts['labels']) if l==1]
                box=[max(0,min(int(xs.min()),*(p[0] for p in positives))-margin_x),
                     max(0,min(int(ys.min()),*(p[1] for p in positives))-margin_y),
                     min(w-1,max(int(xs.max()),*(p[0] for p in positives))+margin_x),
                     min(h-1,max(int(ys.max()),*(p[1] for p in positives))+margin_y)]
                attempt('target_box_points',{**prompts,'box':box})
                selected,consistent=choose(candidates)
    winner=candidates[selected]
    trimmed,removed=trim_thin_appendage(winner['mask'],anchor)
    if removed:winner={**winner,'mask':trimmed}
    trace={'version':VERSION,'status':'consistent' if consistent else 'uncertain',
           'selected_attempt':selected,'selected_strategy':winner['info']['automatic_strategy'],
           'changed':bool(np.any(winner['mask']!=candidates[0]['mask'])),
           'agreement':winner['agreement'],'seed_fallback':seed_error,'errors':errors,
           'depth_guidance':depth_info,
           'lateral_background_points':[point for _,point,_ in probes],
           'neighbor_evidence':'available' if exclusions else 'unavailable',
           'thin_appendage_px':removed,
           'attempts':[{'strategy':c['info']['automatic_strategy'],**c['metrics'],'agreement':c['agreement']} for c in candidates],
           'note':'中央目标的不同提示结果一致性检查；不是猪只数量检测或实测准确率，不裁切无效深度处的轮廓'}
    info={**winner['info'],'itof_target':trace}
    return winner['mask'],info,attempts
