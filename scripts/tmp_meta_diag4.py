import json,urllib.request,datetime as d
H={'User-Agent':'weather-verifier/1.0'}
for m in ['cmc_gem_gdps_0p125', 'cmc_gem_gdps_0125', 'cmc_gem_gdps_native', 'cmc_gem_gdps_012', 'cmc_gem_gdps_hd', 'cmc_gem_gdps_12km', 'cmc_gem_gdps_0p12', 'cmc_gem_gdps_125', 'cmc_gem_gdps_high_res', 'cmc_gem_hrdps_west', 'cmc_gem_hrdps_continental', 'cmc_gem_gdps_new', 'cmc_gem_gdps_grib', 'cmc_gem_gdps_0p15', 'cmc_gem_gdps_15km', 'cmc_gem_gdps_13km', 'cmc_gem_gdps_hres', 'cmc_gdps', 'cmc_gem_gdps_l']:
 try:
  j=json.load(urllib.request.urlopen(urllib.request.Request('https://api.open-meteo.com/data/%s/static/meta.json'%m,headers=H),timeout=20))
  print('OK',m,'init',d.datetime.fromtimestamp(j['last_run_initialisation_time'],d.UTC).strftime('%m-%d %H:%M'),'avail',d.datetime.fromtimestamp(j['last_run_availability_time'],d.UTC).strftime('%m-%d %H:%M'),'int',j.get('update_interval_seconds'))
 except Exception as e: print('no',m)
