"""Reproduce numerical tables in lecture 09 (formerly 12).

All generated measurements are SYNTHETIC teaching examples, seed=12.
Validated with Python 3.12, numpy 2.3.5, scipy 1.17.0, scikit-learn 1.8.0.
Run from repo root:
    python machine_learning/examples/lecture09.py --output /tmp/lecture09
Optional audit of the public Kaggle pH CSV, downloaded separately:
    python machine_learning/examples/lecture09.py --output /tmp/lecture09 --ph-csv ph-data.csv
Or add --download-ph to download Kaggle's current published ZIP. The CSV must match
the SHA256 of the v1 snapshot audited on 2026-11-09; a different snapshot is rejected.
The source data are written only inside the explicit output folder.
CV results below are DEVELOPMENT comparisons, not an independent final test.
"""
from __future__ import annotations
import argparse
import csv
import hashlib
import io
import json
import platform
from pathlib import Path
import urllib.request
import zipfile
import numpy as np
import scipy
from scipy.stats import norm
import sklearn
from sklearn.cluster import KMeans
from sklearn.cross_decomposition import PLSRegression
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import Lasso, Ridge
from sklearn.metrics import adjusted_rand_score, silhouette_score
from sklearn.model_selection import GroupKFold, cross_val_score, train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

SEED = 12
PH_URL = 'https://www.kaggle.com/api/v1/datasets/download/robjan/ph-recognition'
PH_EXPECTED_SHA256 = 'f8d01107c90c41d9b6ea021508321cea0d1d0591848c62d0d9a8b87dfe19b059'

def save_csv(path, headers, rows):
    with path.open('w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerows(rows)

def manual_results():
    x = np.array([-1., 0., 1.]); y = np.array([63., 65., 67.])
    ridge = []
    for alpha in [0., 2., 6.]:
        slope = float(x @ (y-y.mean()) / (x@x + alpha))
        ridge.append({'alpha':alpha, 'slope':slope, 'predictions':(y.mean()+slope*x).tolist()})
    lasso = []
    for alpha in [0.5, 1., 4./3.]:
        m=Lasso(alpha=alpha,tol=1e-12).fit(x[:,None],y)
        lasso.append({'alpha':alpha,'slope':float(m.coef_[0]),'predictions':m.predict(x[:,None]).tolist()})
    tree_y=np.array([4.,6.,10.,12.]); f0=np.full(4,tree_y.mean())
    residual=tree_y-f0; h1=np.array([-3.,-3.,3.,3.]); f1=f0+.5*h1
    nn_x=np.array([.2,.4,.6]); W1=np.array([[1.,-1.,.5],[-.5,1.,1.]])
    b1=np.array([0.,-.2]); w2=np.array([2.,-1.]); b2=7.
    h=np.maximum(W1@nn_x+b1,0); pred=float(w2@h+b2)
    target=7.; grad=2*(pred-target)*h; w2new=w2-.1*grad
    pred_new=float(w2new@h+b2)
    candidates=[]
    for name,mu,sigma in [('A',95.,2.),('B',90.,8.)]:
        z=(mu-94.)/sigma
        candidates.append({'name':name,'mu':mu,'sigma':sigma,'ucb_kappa1':mu+sigma,'z':z,'ei':float((mu-94.)*norm.cdf(z)+sigma*norm.pdf(z))})
    return {'ridge':ridge,'lasso_sklearn_normalization':lasso,
        'pca_pls':{'sum_x2_useful':2,'sum_x2_background':150,'crossprod_useful_y':2,'crossprod_background_y':0,'background_variance_share':150/152},
        'tree_boosting':{'y':tree_y.tolist(),'F0':f0.tolist(),'residual':residual.tolist(),'h1':h1.tolist(),'F1':f1.tolist(),'SSE_constant':float(sum((tree_y-f0)**2)),'SSE_tree':4.,'SSE_boost':float(sum((tree_y-f1)**2)),'MAE_constant':float(abs(tree_y-f0).mean()),'MAE_boost':float(abs(tree_y-f1).mean())},
        'ridge_eigenvalue_shrinkage':[{'eigenvalue':lam,'alpha':2.,'factor':lam/(lam+2.)} for lam in [100.,1.]],
        'forest_variance_ratio':{'B':100,'rho':.3,'ratio':.3+.7/100},
        'convex_hull_example':{'training_points':[[0,0],[1,0],[0,1]],'candidates':[{'point':[.2,.3],'inside_hull':True},{'point':[.8,.8],'inside_hull':False}]},
        'illustrative_permutation':{'baseline_mae':2.3,'permuted_mae':4.8,'importance':4.8-2.3},
        'blocked_comparison':{'A':[94,96,95],'B':[96,95,98],'paired_differences':[2,-1,3],'mean_difference':4/3,'independent_day_contrasts':3},
        'neural_network':{'x':nn_x.tolist(),'W1':W1.tolist(),'b1':b1.tolist(),'hidden':h.tolist(),'w2':w2.tolist(),'b2':b2,'prediction':pred,'target':target,'loss':(pred-target)**2,'gradient_w2':grad.tolist(),'learning_rate':.1,'new_w2':w2new.tolist(),'new_prediction':pred_new,'new_loss':(pred_new-target)**2},
        'acquisition':{'best':94,'candidates':candidates,'ucb_switch_kappa':5/6},
        'rl':{'gamma':.9,'fast':3+.9*(-6),'slow':.9*4,'switch_gamma':.3}}

def spectra_results(out):
    rng=np.random.default_rng(SEED); n=30; channels=24; groups=np.arange(n)
    c=rng.uniform(.1,1.,n); axis=np.linspace(0,1,channels)
    peak=np.exp(-.5*((axis-.55)/.12)**2)
    X=.8+c[:,None]*peak+rng.normal(0,.04,(n,channels))
    y=2.+3.2*c+rng.normal(0,.12,n)
    cv=GroupKFold(n_splits=5); rows=[]
    models={'constant':DummyRegressor()}
    models.update({f'PLS_{k}':make_pipeline(StandardScaler(),PLSRegression(n_components=k,scale=False)) for k in range(1,5)})
    for name, model in models.items():
        mae=-cross_val_score(model,X,y,cv=cv,groups=groups,scoring='neg_mean_absolute_error')
        rows.append({'model':name,'fold_mae':mae.tolist(),'mean_mae':float(mae.mean()),'sd_across_folds':float(mae.std())})
    save_csv(out/'spectra_synthetic.csv',['batch','concentration','y']+[f'channel_{i+1}' for i in range(channels)],[[int(i),c[i],y[i],*X[i]] for i in range(n)])
    save_csv(out/'spectra_axis.csv',['channel','normalized_position'],list(enumerate(axis,1)))
    return rows

def tabular_results(out):
    rng=np.random.default_rng(SEED); groups=np.repeat(np.arange(12),4)
    temp=rng.uniform(75,105,48); fraction=rng.uniform(0,3,48)
    X=np.column_stack((temp,fraction)); y=(40+.05*(temp-90)**2+3*fraction+rng.normal(0,2,12)[groups]+rng.normal(0,1,48))
    cv=GroupKFold(n_splits=4)
    models={'constant':DummyRegressor(),'ridge':make_pipeline(StandardScaler(),Ridge(alpha=10)),
      'forest':RandomForestRegressor(n_estimators=100,min_samples_leaf=3,random_state=SEED),
      'boosting':GradientBoostingRegressor(n_estimators=60,learning_rate=.05,max_depth=2,min_samples_leaf=3,random_state=SEED)}
    rows=[]
    for name,m in models.items():
        maes=-cross_val_score(m,X,y,cv=cv,groups=groups,scoring='neg_mean_absolute_error')
        rows.append({'model':name,'fold_mae':maes.tolist(),'mean_mae':float(maes.mean())})
    split_groups=[{'fold':i+1,'train_campaigns':np.unique(groups[tr]).tolist(),'validation_campaigns':np.unique(groups[te]).tolist()} for i,(tr,te) in enumerate(cv.split(X,y,groups))]
    save_csv(out/'tabular_synthetic.csv',['campaign','temperature_C','fraction_pct','y'],[[int(groups[i]),temp[i],fraction[i],y[i]] for i in range(48)])
    return {'scores':rows,'fold_groups':split_groups}

def cluster_results(out):
    rng=np.random.default_rng(SEED); axis=np.linspace(0,1,24); centers=np.r_[np.full(15,.35),np.full(15,.70)]
    X=np.array([np.exp(-.5*((axis-c)/.12)**2)+rng.normal(0,.06,axis.size) for c in centers])
    Xs=StandardScaler().fit_transform(X)
    silhouettes=[]
    for k in [2,3,4]:
        labs=KMeans(n_clusters=k,n_init=10,random_state=SEED).fit_predict(Xs)
        silhouettes.append({'k':k,'silhouette':float(silhouette_score(Xs,labs))})
    labels=KMeans(n_clusters=2,n_init=10,random_state=SEED).fit_predict(Xs); aris=[]
    for rep in range(3):
        idx=rng.choice(len(Xs),size=24,replace=False)
        lab=KMeans(n_clusters=2,n_init=10,random_state=rep).fit_predict(Xs[idx])
        aris.append(float(adjusted_rand_score(labels[idx],lab)))
    save_csv(out/'clusters_synthetic.csv',['sample','peak_center']+[f'channel_{i+1}' for i in range(24)],[[i,centers[i],*X[i]] for i in range(30)])
    return {'silhouette':silhouettes,'ARI_on_same_subsample_objects':aris,'scope':'Descriptive check, shared full-data scaler. Not external validation.'}

def audit_ph(raw):
    # CSV is source data, not a laboratory validation sample.
    rows=list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))
    fields=list(rows[0]); values=[tuple(int(r[k]) for k in fields) for r in rows]
    if fields != ['blue','green','red','label']:
        raise ValueError(f'Unexpected dataset schema: {fields}')
    tr,te=train_test_split(np.arange(len(values)),test_size=.2,random_state=SEED)
    train_set={values[i] for i in tr}; seen=sum(values[i] in train_set for i in te)
    rgb_labels={}
    for b,g,r,y in values: rgb_labels.setdefault((b,g,r),set()).add(y)
    return {'source':PH_URL,'sha256_csv':hashlib.sha256(raw).hexdigest(),'csv_bytes':len(raw),'rows':len(values),'columns':fields,'unique_full_rows':len(set(values)),'duplicate_full_rows':len(values)-len(set(values)),
            'feature_min':[min(r[j] for r in values) for j in range(3)],'feature_max':[max(r[j] for r in values) for j in range(3)],'labels':sorted(set(r[3] for r in values)),
            'rgb_groups':len(rgb_labels),'rgb_groups_with_multiple_labels':sum(len(s)>1 for s in rgb_labels.values()),'missing_cells':sum(v=='' for row in rows for v in row.values()),
            'random_row_split':{'random_state':SEED,'train_rows':len(tr),'test_rows':len(te),'test_rows_exactly_seen_in_train':int(seen)},'first_rows':[list(r) for r in values[:8]],'scope':'Dataset audit only. No claim about independent solutions, photographs or devices.'}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);p.add_argument('--ph-csv',type=Path);p.add_argument('--download-ph',action='store_true');a=p.parse_args()
    if a.ph_csv and a.download_ph:p.error('Use only one pH input option.')
    a.output.mkdir(parents=True,exist_ok=True)
    result={'data_status':'SYNTHETIC except optional explicitly sourced pH audit','seed':SEED,'versions':{'python':platform.python_version(),'numpy':np.__version__,'scipy':scipy.__version__,'scikit_learn':sklearn.__version__},'manual':manual_results(),'PLS':spectra_results(a.output),'tabular':tabular_results(a.output),'clusters':cluster_results(a.output)}
    if a.download_ph:
        with urllib.request.urlopen(PH_URL,timeout=60) as r:data=r.read()
        with zipfile.ZipFile(io.BytesIO(data)) as z:raw=z.read('ph-data.csv')
        if hashlib.sha256(raw).hexdigest() != PH_EXPECTED_SHA256:
            raise ValueError('Published pH CSV changed. Audit the new version separately before comparing to these slides.')
        (a.output/'ph-data.csv').write_bytes(raw);result['pH_audit']=audit_ph(raw)
    elif a.ph_csv:result['pH_audit']=audit_ph(a.ph_csv.read_bytes())
    (a.output/'results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    save_csv(a.output/'model_cv_mae.csv',['model','fold1','fold2','fold3','fold4','mean'],[[r['model'],*r['fold_mae'],r['mean_mae']] for r in result['tabular']['scores']])
    save_csv(a.output/'pls_cv_mae.csv',['model','fold1','fold2','fold3','fold4','fold5','mean','sd_folds'],[[r['model'],*r['fold_mae'],r['mean_mae'],r['sd_across_folds']] for r in result['PLS']])
    print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
