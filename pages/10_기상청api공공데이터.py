
import streamlit as st
import pandas as pd
import requests
import plotly.express as px

from datetime import datetime, timedelta, timezone
from urllib.parse import unquote

# =====================================
# 1. 페이지 설정
# =====================================

st.set_page_config(
    page_title="전국 기상예보",
    page_icon="🌤️",
    layout="wide"
)

st.title("🌤️ 전국 실시간 기상예보")
st.write("기상청 API를 활용한 3일간의 상세 날씨 예보")

# 한국 표준시
KST = timezone(timedelta(hours=9))
now = datetime.now(KST)
today = now.date()

# =====================================
# 2. API 인증키
# =====================================

try:
    API_KEY = unquote(
        str(st.secrets["kma_api"]).strip()
    )
except Exception:
    st.error("Streamlit Secrets에 kma_api를 설정해주세요.")
    st.stop()

# =====================================
# 3. 지역별 기상청 격자 좌표
# =====================================

regions = {
    "서울특별시": (60, 127),
    "부산광역시": (98, 76),
    "대구광역시": (89, 90),
    "인천광역시": (55, 124),
    "광주광역시": (58, 74),
    "대전광역시": (67, 100),
    "울산광역시": (102, 84),
    "세종특별자치시": (66, 103),
    "수원시": (60, 121),
    "춘천시": (73, 134),
    "청주시": (69, 106),
    "천안시": (63, 110),
    "전주시": (63, 89),
    "목포시": (50, 67),
    "포항시": (102, 94),
    "창원시": (90, 77),
    "제주시": (52, 38)
}

region = st.selectbox(
    "📍 지역을 선택해주세요.",
    list(regions.keys())
)

nx, ny = regions[region]

if st.button("🔄 최신 예보 새로고침"):
    st.cache_data.clear()
    st.rerun()

st.caption(
    f"조회 시각: {now.strftime('%Y-%m-%d %H:%M')} (한국시간)"
)

# =====================================
# 4. 예보 발표 시각 계산
# =====================================

def get_base_times(current):

    hours = [2, 5, 8, 11, 14, 17, 20, 23]
    candidates = []

    # 최근 2일간의 발표 시각 생성
    for offset in range(2):

        day = current - timedelta(days=offset)

        for hour in hours:

            base = day.replace(
                hour=hour,
                minute=0,
                second=0,
                microsecond=0
            )

            # 발표 후 데이터 제공 지연 고려
            if base + timedelta(minutes=15) <= current:
                candidates.append(base)

    return sorted(candidates, reverse=True)


# =====================================
# 5. 기상청 API 데이터 요청
# =====================================

@st.cache_data(ttl=600, show_spinner=False)
def fetch_weather(base_date, base_time, nx, ny):

    url = (
        "https://apis.data.go.kr/1360000/"
        "VilageFcstInfoService_2.0/getVilageFcst"
    )

    params = {
        "serviceKey": API_KEY,
        "pageNo": 1,
        "numOfRows": 1000,
        "dataType": "JSON",
        "base_date": base_date,
        "base_time": base_time,
        "nx": nx,
        "ny": ny
    }

    all_items = []

    try:

        while True:

            response = requests.get(
                url,
                params=params,
                timeout=20
            )

            if response.status_code != 200:
                return [], f"HTTP {response.status_code}"

            data = response.json()["response"]
            header = data["header"]

            result_code = str(
                header.get("resultCode", "")
            )

            if result_code not in ["00", "0"]:
                return [], (
                    f"API 오류 코드: {result_code}"
                )

            body = data.get("body", {})
            items = body.get("items", {})

            if not isinstance(items, dict):
                break

            page_items = items.get("item", [])

            if not page_items:
                break

            all_items.extend(page_items)

            total = int(
                body.get("totalCount", len(all_items))
            )

            if len(all_items) >= total:
                break

            params["pageNo"] += 1

        return all_items, None

    except requests.exceptions.Timeout:
        return [], "API 응답 시간 초과"

    except requests.exceptions.RequestException:
        return [], "API 서버 연결 오류"

    except (ValueError, KeyError, TypeError):
        return [], "API 응답 형식 오류"


# =====================================
# 6. 최신 예보 및 이전 예보 불러오기
# =====================================

weather_records = {}
release_time = None
errors = []

base_times = get_base_times(now)

target_dates = [
    (today + timedelta(days=i)).strftime("%Y%m%d")
    for i in range(3)
]

# 아침, 정오, 저녁
target_times = {
    "0600": "아침",
    "1200": "정오",
    "1800": "저녁"
}

required_slots = {
    (date, time)
    for date in target_dates
    for time in target_times
}

required_categories = {
    "TMP", "SKY", "PTY", "POP",
    "PCP", "REH", "WSD", "VEC"
}

with st.spinner("기상청에서 예보를 불러오는 중입니다..."):

    for base in base_times[:10]:

        base_date = base.strftime("%Y%m%d")
        base_time = base.strftime("%H%M")

        items, error = fetch_weather(
            base_date,
            base_time,
            nx,
            ny
        )

        if error:
            errors.append(error)
            continue

        if not items:
            continue

        if release_time is None:
            release_time = base

        # 최신 발표 자료를 우선 사용
        for item in items:

            date = item["fcstDate"]
            time = item["fcstTime"]
            category = item["category"]
            value = item["fcstValue"]

            if date not in target_dates:
                continue

            key = (date, time)

            if key not in weather_records:
                weather_records[key] = {}

            weather_records[key].setdefault(
                category, value
            )

        # 필요한 시간별 자료가 모두 있는지 확인
        complete = all(
            required_categories.issubset(
                weather_records.get(slot, {}).keys()
            )
            for slot in required_slots
        )

        # 일별 최고·최저기온 확인
        extremes_complete = all(
            all(
                any(
                    d == date and category in values
                    for (d, t), values
                    in weather_records.items()
                )
                for category in ["TMN", "TMX"]
            )
            for date in target_dates
        )

        if complete and extremes_complete:
            break

if not weather_records:

    st.error("기상예보를 불러오지 못했습니다.")

    if errors:
        st.warning(errors[0])

    st.info(
        "API 인증키와 공공데이터포털의 "
        "단기예보 조회서비스 활용 승인을 확인해주세요."
    )

    st.stop()

st.success(f"{region} 기상예보 조회 완료")

if release_time:
    st.caption(
        "가장 최근 예보 발표 시각: "
        + release_time.strftime("%Y-%m-%d %H:%M")
    )

st.caption(
    "이미 지난 시간은 조회 가능한 이전 발표 예보로 "
    "표시됩니다. 실제 관측값과 다를 수 있습니다."
)

# =====================================
# 7. 날씨 상태 변환
# =====================================

def get_weather(sky, pty):

    precipitation = {
        "1": ("🌧️", "비"),
        "2": ("🌨️", "비 또는 눈"),
        "3": ("❄️", "눈"),
        "4": ("🌦️", "소나기")
    }

    if pty in precipitation:
        return precipitation[pty]

    if pty != "0":
        return "❔", "정보 없음"

    sky_states = {
        "1": ("☀️", "맑음"),
        "3": ("⛅", "구름 많음"),
        "4": ("☁️", "흐림")
    }

    return sky_states.get(
        sky, ("❔", "정보 없음")
    )


# =====================================
# 8. 풍향 변환
# =====================================

def get_wind_direction(value):

    directions = [
        "북", "북북동", "북동", "동북동",
        "동", "동남동", "남동", "남남동",
        "남", "남남서", "남서", "서남서",
        "서", "서북서", "북서", "북북서"
    ]

    try:
        degree = float(value)

        if not 0 <= degree <= 360:
            return "정보 없음"

        index = int((degree + 11.25) / 22.5) % 16

        return directions[index] + "풍"

    except (ValueError, TypeError):
        return "정보 없음"


# =====================================
# 9. 데이터 처리
# =====================================

def safe_float(value):

    try:
        number = float(value)

        if number <= -900:
            return None

        return number

    except (ValueError, TypeError):
        return None


def format_value(value, unit):

    number = safe_float(value)

    if number is None:
        return "정보 없음"

    return f"{number:g}{unit}"


def format_rain(value):

    if value is None:
        return "정보 없음"

    if value == "강수없음":
        return "0mm"

    number = safe_float(value)

    if number is not None:
        return f"{number:g}mm"

    return str(value)


rows = []

for i in range(3):

    date = today + timedelta(days=i)
    date_str = date.strftime("%Y%m%d")

    for time, label in target_times.items():

        values = weather_records.get(
            (date_str, time), {}
        )

        icon, weather = get_weather(
            values.get("SKY"),
            values.get("PTY")
        )

        rows.append({
            "날짜": date.strftime("%Y-%m-%d"),
            "시간": f"{time[:2]}:{time[2:]}",
            "시간대": label,
            "아이콘": icon,
            "날씨": weather,
            "기온": safe_float(values.get("TMP")),
            "강수확률": safe_float(values.get("POP")),
            "강수량": format_rain(values.get("PCP")),
            "습도": safe_float(values.get("REH")),
            "풍속": safe_float(values.get("WSD")),
            "풍향": get_wind_direction(
                values.get("VEC")
            ),
            "예보존재": bool(values)
        })

df = pd.DataFrame(rows)

df["예보시각"] = pd.to_datetime(
    df["날짜"] + " " + df["시간"]
)

# =====================================
# 10. 날짜별 최고·최저 기온
# =====================================

def get_daily_temperature(date_str, category):

    entries = sorted(weather_records.items())

    for (date, time), values in entries:

        if date == date_str and category in values:

            value = safe_float(values[category])

            if value is not None:
                return f"{value:g}°C"

    return "정보 없음"


# =====================================
# 11. 날짜별 날씨 카드
# =====================================

weekdays = [
    "월", "화", "수", "목",
    "금", "토", "일"
]

day_names = ["오늘", "내일", "모레"]

st.header(f"📅 {region} 3일간의 기상예보")

for i in range(3):

    date = today + timedelta(days=i)

    date_str = date.strftime("%Y%m%d")
    display_date = date.strftime("%Y-%m-%d")

    weekday = weekdays[date.weekday()]

    daily = df[df["날짜"] == display_date]

    st.subheader(
        f"{day_names[i]} | "
        f"{date.month}월 {date.day}일 ({weekday})"
    )

    low = get_daily_temperature(date_str, "TMN")
    high = get_daily_temperature(date_str, "TMX")

    st.markdown(
        f"🔵 **최저기온: {low}**　"
        f"🔴 **최고기온: {high}**"
    )

    columns = st.columns(3)

    for col, (_, row) in zip(
        columns, daily.iterrows()
    ):

        with col:

            with st.container(border=True):

                st.markdown(
                    f"#### {row['시간대']} "
                    f"({row['시간']})"
                )

                if not row["예보존재"]:
                    st.info("예보 없음")
                    continue

                st.markdown(
                    f"# {row['아이콘']}"
                )

                st.metric(
                    "기온",
                    format_value(row["기온"], "°C")
                )

                st.write(
                    f"**날씨: {row['날씨']}**"
                )

                st.write(
                    "☔ 강수확률: "
                    + format_value(
                        row["강수확률"], "%"
                    )
                )

                st.write(
                    f"🌧️ 강수량: {row['강수량']}"
                )

                st.write(
                    "💧 습도: "
                    + format_value(
                        row["습도"], "%"
                    )
                )

                st.write(
                    "💨 풍속: "
                    + format_value(
                        row["풍속"], "m/s"
                    )
                )

                st.write(
                    f"🧭 풍향: {row['풍향']}"
                )

    st.divider()

# =====================================
# 12. 시간별 기온 그래프
# =====================================

st.header("📈 기상예보 데이터 분석")

fig_temp = px.line(
    df,
    x="예보시각",
    y="기온",
    markers=True,
    title="시간별 기온 변화",
    labels={
        "예보시각": "날짜 및 시간",
        "기온": "기온(°C)"
    }
)

fig_temp.update_traces(
    line=dict(color="#FF4081", width=3),
    marker=dict(size=9),
    connectgaps=False
)

fig_temp.update_layout(
    hovermode="x unified",
    font=dict(
        family="Arial, Malgun Gothic, sans-serif"
    )
)

fig_temp.update_xaxes(
    tickformat="%m/%d %H:%M"
)

st.plotly_chart(
    fig_temp,
    use_container_width=True
)

# =====================================
# 13. 강수확률 그래프
# =====================================

fig_rain = px.bar(
    df,
    x="예보시각",
    y="강수확률",
    title="시간별 강수확률",
    labels={
        "예보시각": "날짜 및 시간",
        "강수확률": "강수확률(%)"
    }
)

fig_rain.update_traces(
    marker_color="#42A5F5"
)

fig_rain.update_yaxes(range=[0, 100])

fig_rain.update_xaxes(
    tickformat="%m/%d %H:%M"
)

st.plotly_chart(
    fig_rain,
    use_container_width=True
)

# =====================================
# 14. 습도 및 풍속 그래프
# =====================================

left, right = st.columns(2)

with left:

    fig_humidity = px.line(
        df,
        x="예보시각",
        y="습도",
        markers=True,
        title="시간별 습도 변화"
    )

    fig_humidity.update_traces(
        line_color="#26A69A",
        connectgaps=False
    )

    fig_humidity.update_yaxes(
        range=[0, 100],
        title="습도(%)"
    )

    fig_humidity.update_xaxes(
        tickformat="%m/%d %H:%M",
        title="날짜 및 시간"
    )

    st.plotly_chart(
        fig_humidity,
        use_container_width=True
    )

with right:

    fig_wind = px.line(
        df,
        x="예보시각",
        y="풍속",
        markers=True,
        title="시간별 풍속 변화"
    )

    fig_wind.update_traces(
        line_color="#7E57C2",
        connectgaps=False
    )

    fig_wind.update_yaxes(
        title="풍속(m/s)",
        rangemode="tozero"
    )

    fig_wind.update_xaxes(
        tickformat="%m/%d %H:%M",
        title="날짜 및 시간"
    )

    st.plotly_chart(
        fig_wind,
        use_container_width=True
    )

# =====================================
# 15. 전체 데이터 표
# =====================================

st.header("📋 전체 기상예보 데이터")

display_df = df.drop(
    columns=[
        "아이콘",
        "예보시각",
        "예보존재"
    ]
).copy()

display_df = display_df.rename(columns={
    "기온": "기온(°C)",
    "강수확률": "강수확률(%)",
    "습도": "습도(%)",
    "풍속": "풍속(m/s)"
})

st.dataframe(
    display_df,
    use_container_width=True,
    hide_index=True
)

# =====================================
# 16. CSV 다운로드
# =====================================

csv = display_df.to_csv(
    index=False
).encode("utf-8-sig")

st.download_button(
    label="📥 기상예보 CSV 다운로드",
    data=csv,
    file_name=f"{region}_{today}_기상예보.csv",
    mime="text/csv"
)

# =====================================
# 17. 데이터 출처 및 안내
# =====================================

st.divider()

st.subheader("ℹ️ 데이터 및 작동 원리")

st.write(
    """
    이 웹앱은 사용자가 지역을 선택하면
    해당 지역의 기상청 격자 좌표를 이용하여
    단기예보 API에 데이터를 요청합니다.

    수집한 데이터를 Pandas로 처리하고
    날짜와 시간별로 분류하여 날씨를 표시합니다.

    Plotly를 활용하여 기온, 강수확률,
    습도, 풍속의 변화를 시각화합니다.
    """
)

st.caption(
    "지역별 대표 격자의 예보이며 "
    "도시 전체의 날씨를 의미하지 않습니다."
)

st.caption(
    "강수량은 해당 예보 시간의 1시간 강수량입니다."
)

st.caption(
    "예보 데이터는 발표 시점에 따라 달라질 수 있습니다."
)

st.markdown(
    "데이터 출처: "
    "[공공데이터포털 기상청 단기예보 조회서비스]"
    "(https://www.data.go.kr/data/15084084/openapi.do)"
)
