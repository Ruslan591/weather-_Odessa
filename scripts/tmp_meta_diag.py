import json,urllib.request,datetime as d
for m in ['dwd_icon_eu','dwd_icon','dwd_icon_d2','ecmwf_ifs025','cmc_gem_gdps','cmc_gem_hrdps','cmc_gem_rdps']:
 try:
  j=json.load(urllib.request.urlopen(urllib.request.Request('https://api.open-meteo.com/data/%s/static/meta.json?x=1'%m,headers={'User-Agent':'weather-verifier/1.0'}),timeout=20))
  f=lambda k:d.datetime.utcfromtimestamp(j[k]).strftime('%m-%d %H:%M') if j.get(k) else None
  print(m,'init',f('last_run_initialisation_time'),'avail',f('last_run_availability_time'),'mod',f('last_run_modification_time'),'int',j.get('update_interval_seconds'))
 except Exception as e: print(m,'ERR',e)
