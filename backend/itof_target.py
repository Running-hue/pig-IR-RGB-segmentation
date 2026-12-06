"""Bounded automatic retries for one central iToF target, without clipping to depth."""
from .core import np, cv2, auto_segment, central_component
from .sam_backend import default_prompts
from .auto_review import overlap, quality_score

VERSION = 'itof-central-target-v2'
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


def metrics(mask, info, core, anchor, exclusions=()):
    foreground=mask>0
    area=float(foreground.mean())
    coverage=float((foreground&core).sum()/max(1,core.sum()))
    quality=quality_score(info)
    hit=bool(foreground[anchor[1],anchor[0]])
    leakage=max((float((foreground&excluded).sum()/max(1,excluded.sum())) for excluded in exclusions),default=0.)
    return {'quality':quality,'area':area,'core_coverage':coverage,'anchor_retained':hit,
            'neighbor_core_overlap':leakage,
            'plausible':bool(.04<=area<=.65 and coverage>=.85 and hit and leakage<=.10 and quality is not None and quality>=.85)}


def choose(candidates):
    """Require agreement between different prompts; prefer an already good original."""
    eligible=[]
    for index,item in enumerate(candidates):
        peers=[overlap(item['mask']>0,other['mask']>0) for j,other in enumerate(candidates)
               if j!=index and other['metrics']['plausible']]
        item['agreement']=max(peers,default=0.)
        if item['metrics']['plausible'] and item['agreement']>=AGREEMENT:eligible.append(index)
    if eligible:
        if 0 in eligible and candidates[0]['metrics']['quality']>=.95:return 0,True
        best=max(eligible,key=lambda i:candidates[i]['metrics']['quality'])
        if 0 in eligible and candidates[best]['metrics']['quality']<candidates[0]['metrics']['quality']+.02:
            return 0,True
        return best,True
    plausible=[i for i,c in enumerate(candidates) if c['metrics']['plausible']]
    return max(plausible or list(range(len(candidates))),key=lambda i:candidates[i]['metrics']['quality'] or 0),False


def infer_target(model, gray, seed, key, valid=None, seed_error=None, depth=None):
    evidence=depth_target(seed,depth)
    if evidence:
        prompts,core,exclusions,depth_info=evidence
    else:
        prompts,core=target_prompts(seed);exclusions=[]
        depth_info={'status':'unavailable','note':'没有可靠的中央深度表面，保留红外提示流程'}
    anchor=prompts['points'][0]
    candidates=[];attempts=[];errors=[]

    def attempt(strategy, prompt, **kwargs):
        try:
            mask,info=model.predict(gray,prompt,key=key,**kwargs)
            raw=model.last_raw_mask.copy();mask=mask.copy()
            if valid is not None:mask[~valid]=0
            info={**info,'automatic_strategy':strategy}
            item={'mask':mask,'info':info,'raw':raw,'metrics':metrics(mask,info,core,anchor,exclusions)}
            candidates.append(item);attempts.append({'info':info,'raw':raw,'mask':mask})
        except (ValueError,RuntimeError,cv2.error) as error:
            errors.append({'strategy':strategy,'error':str(error)})

    attempt('original_point',default_prompts(seed))
    attempt('depth_body_points' if evidence else 'central_body_points',prompts)
    if not candidates:
        raise ValueError('自动目标分割失败：'+'；'.join(e['error'] for e in errors))
    selected,consistent=choose(candidates)
    if not (consistent and selected==0 and candidates[0]['metrics']['quality']>=.95):
        if getattr(model,'supports_multimask',False):
            def select_mask(masks,scores):
                ranks=[]
                for raw,score in zip(masks,scores):
                    mask=(raw>0).astype(np.uint8)*255
                    if valid is not None:mask[~valid]=0
                    measure=metrics(mask,{'predicted_quality':float(score)},core,anchor,exclusions)
                    probe=next((c['mask'] for c in candidates if c['info']['automatic_strategy'] in {'central_body_points','depth_body_points'}),candidates[selected]['mask'])
                    ranks.append((int(measure['plausible']),float(score)+.15*overlap(mask>0,probe>0)))
                return max(range(len(ranks)),key=lambda i:ranks[i])
            negatives=[p for p,l in zip(prompts['points'],prompts['labels']) if l==0]
            attempt('point_multimask',{'points':[anchor]+negatives,'labels':[1]+[0]*len(negatives),'box':None},
                    multimask_output=True,candidate_selector=select_mask)
            selected,consistent=choose(candidates)
        if not consistent or candidates[selected]['metrics']['quality']<.95:
            reference=candidates[selected]['mask']>0;ys,xs=np.nonzero(reference)
            if len(xs):
                h,w=gray.shape;margin=max(8,round(min(h,w)*.025))
                positives=[p for p,l in zip(prompts['points'],prompts['labels']) if l==1]
                box=[max(0,min(int(xs.min()),*(p[0] for p in positives))-margin),
                     max(0,min(int(ys.min()),*(p[1] for p in positives))-margin),
                     min(w-1,max(int(xs.max()),*(p[0] for p in positives))+margin),
                     min(h-1,max(int(ys.max()),*(p[1] for p in positives))+margin)]
                attempt('target_box_points',{**prompts,'box':box})
                selected,consistent=choose(candidates)
    winner=candidates[selected]
    trace={'version':VERSION,'status':'consistent' if consistent else 'uncertain',
           'selected_attempt':selected,'selected_strategy':winner['info']['automatic_strategy'],
           'changed':bool(np.any(winner['mask']!=candidates[0]['mask'])),
           'agreement':winner['agreement'],'seed_fallback':seed_error,'errors':errors,
           'depth_guidance':depth_info,
           'attempts':[{'strategy':c['info']['automatic_strategy'],**c['metrics'],'agreement':c['agreement']} for c in candidates],
           'note':'中央目标的不同提示结果一致性检查；不是猪只数量检测或实测准确率，不裁切无效深度处的轮廓'}
    info={**winner['info'],'itof_target':trace}
    return winner['mask'],info,attempts
