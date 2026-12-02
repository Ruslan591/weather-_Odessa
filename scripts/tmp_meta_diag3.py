import json,urllib.request,datetime as d
H={'User-Agent':'weather-verifier/1.0'}
for m in ['cmc_gem_gdps_native','cmc_gem_global','cmc_gem_gdps_v2','cmc_gem','cmc_gem_global_native','cmc_gem_gdps_hires','cmc_gem_glb']:
 try:
  j=json.load(urllib.request.urlopen(urllib.request.Request('https://api.open-meteo.com/data/%s/static/meta.json'%m,headers=H),timeout=20))
  print(m,'init',d.datetime.fromtimestamp(j['last_run_initialisation_time'],d.UTC).strftime('%m-%d %H:%M'),'avail',d.datetime.fromtimestamp(j['last_run_availability_time'],d.UTC).strftime('%m-%d %H:%M'))
 except Exception as e: print(m,'ERR',str(e)[:30])
