import sys
sys.path.insert(0, "/opt/weather-tg")
import weather_tg_ai as ai
digest = ("🏛 Сводка ГМЦ, наблюдения 14:00\n🌡 2,7°C, облачно с прояснениями, без осадков\n"
          "💨 ветер северо-западный, слабый, 2 м/с, порывы до 5 м/с\n🌊 вода +5,7°")
for i in range(2):
    v = ai.verdict(digest, [], print)
    print("VERDICT:", v)
print(ai.models_note("test"))
