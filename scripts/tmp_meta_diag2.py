import json,urllib.request,re,datetime as d
H={'User-Agent':'weather-verifier/1.0'}
def g(u):
 return urllib.request.urlopen(urllib.request.Request(u,headers=H),timeout=25).read().decode('utf-8','replace')
for m in ['dwd_icon_eu_native','dwd_icon_native','dwd_icon_eu_model_level','dwd_icon_model_level','dwd_aicon','dwd_icon_global_native','dwd_icon_eu_v2','dwd_icon_v2']:
 try:
  j=json.loads(g('https://api.open-meteo.com/data/%s/static/meta.json'%m))
  print(m,'init',d.datetime.fromtimestamp(j['last_run_initialisation_time'],d.UTC).strftime('%m-%d %H:%M'),'avail',d.datetime.fromtimestamp(j['last_run_availability_time'],d.UTC).strftime('%m-%d %H:%M'))
 except Exception as e: print(m,'ERR',str(e)[:40])
try:
 s=g('https://open-meteo.com/en/docs/model-updates')
 ids=sorted(set(re.findall(r'(?:dwd|icon)[a-z0-9_]*',s)))
 print('IDS',ids[:60])
except Exception as e: print('docs ERR',str(e)[:60])
a=json.loads(g('https://api.open-meteo.com/v1/forecast?latitude=46.43&longitude=30.74&hourly=temperature_2m&models=icon_eu,icon_global,gem_global&forecast_days=1&timezone=UTC'))
print({k:v[:3] for k,v in a['hourly'].items() if k!='time'})
