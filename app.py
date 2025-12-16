import streamlit as st
from openai import OpenAI
from tavily import TavilyClient
import json
import base64
import folium
from streamlit_folium import st_folium
import re
import pandas as pd
import io

# 1. 페이지 설정
st.set_page_config(page_title="AI Travel Planner Pro", layout="wide")
st.title("✈️ AI 여행 플래너 Pro")

# 2. 세션 상태 초기화
if "messages" not in st.session_state:
    st.session_state.messages = [
        {"role": "assistant", "content": "안녕하세요! 어디로 여행 가시나요?"}
    ]
if "current_plan" not in st.session_state:
    st.session_state.current_plan = [] 

# 3. 사이드바 (API 키 자동 로드 로직)
with st.sidebar:
    st.header("🔑 API Key 설정")
    
    # [핵심] secrets.toml 파일에서 키를 찾아보고, 없으면 입력창 띄우기
    
    # 1. OpenAI 키 처리
    if "OPENAI_API_KEY" in st.secrets:
        openai_api_key = st.secrets["OPENAI_API_KEY"]
        st.success("✅ OpenAI 키가 로드되었습니다.")
    else:
        openai_api_key = st.text_input("OpenAI API Key", type="password")

    # 2. Tavily 키 처리
    if "TAVILY_API_KEY" in st.secrets:
        tavily_api_key = st.secrets["TAVILY_API_KEY"]
        st.success("✅ Tavily 키가 로드되었습니다.")
    else:
        tavily_api_key = st.text_input("Tavily API Key", type="password")
    
    st.markdown("---")
    st.header("📂 프로젝트 관리")
    
    # [기능 1] JSON 저장
    if st.session_state.current_plan or len(st.session_state.messages) > 1:
        save_data = {
            "messages": st.session_state.messages,
            "plan": st.session_state.current_plan
        }
        json_string = json.dumps(save_data, ensure_ascii=False, indent=2)
        st.download_button(
            label="💾 프로젝트 저장 (.json)",
            data=json_string,
            file_name="travel_project.json",
            mime="application/json"
        )
    
    # [기능 2] 엑셀 다운로드
    if st.session_state.current_plan:
        try:
            df_export = pd.DataFrame(st.session_state.current_plan)
            if 'day' in df_export.columns:
                df_export['day'] = df_export['day'].astype(str).str.extract(r'(\d+)').fillna(1).astype(int)
                df_export = df_export.sort_values('day')
            
            col_map = {'day': '일차', 'name': '장소명', 'category': '구분', 'cost': '비용', 'info': '상세 정보', 'lat': '위도', 'lng': '경도'}
            avail_cols = [c for c in col_map.keys() if c in df_export.columns]
            df_final = df_export[avail_cols].rename(columns=col_map)
            
            output = io.BytesIO()
            with pd.ExcelWriter(output, engine='openpyxl') as writer:
                df_final.to_excel(writer, index=False, sheet_name='여행일정')
            
            st.download_button(
                label="📥 엑셀로 일정 받기 (.xlsx)",
                data=output.getvalue(),
                file_name="my_travel_plan.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )
        except Exception as e:
            st.error(f"엑셀 변환 오류: {e}")

    # [기능 3] 불러오기
    uploaded_file = st.file_uploader("📂 저장된 파일 불러오기", type=["json"])
    if uploaded_file is not None:
        try:
            loaded_data = json.load(uploaded_file)
            if "messages" in loaded_data and "plan" in loaded_data:
                if st.button("복원하기"):
                    st.session_state.messages = loaded_data["messages"]
                    st.session_state.current_plan = loaded_data["plan"]
                    st.success("복원되었습니다!")
                    st.rerun()
        except Exception as e:
            st.error(f"파일 오류: {e}")

    st.markdown("---")
    if st.button("🗑️ 대화 초기화"):
        st.session_state.messages = [{"role": "assistant", "content": "초기화되었습니다. 새로운 여행 계획을 말해주세요!"}]
        st.session_state.current_plan = []
        st.rerun()

# 4. 핵심 로직
def split_text_and_data(full_response):
    pattern = r"```json\s*(\[.*?\])\s*```"
    match = re.search(pattern, full_response, re.DOTALL)
    clean_text = full_response
    parsed_data = None

    if match:
        json_str = match.group(1)
        clean_text = full_response.replace(match.group(0), "").strip()
    else:
        pattern_raw = r"(\[\s*\{.*\}\s*\])"
        match_raw = re.search(pattern_raw, full_response, re.DOTALL)
        if match_raw:
            json_str = match_raw.group(1)
            clean_text = full_response.replace(json_str, "").strip()
        else: json_str = None

    if json_str:
        try:
            parsed_data = json.loads(json_str)
        except:
            try:
                fixed = json_str.replace("'", '"')
                parsed_data = json.loads(fixed)
            except: parsed_data = None
    
    if isinstance(parsed_data, dict): parsed_data = [parsed_data]
    return clean_text, parsed_data

def get_ai_response(messages, openai_key, tavily_key):
    client = OpenAI(api_key=openai_key)
    tavily = TavilyClient(api_key=tavily_key)
    tools = [{"type": "function", "function": {"name": "tavily_search", "description": "Get travel info", "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}}]
    system_prompt = """당신은 전문 여행 플래너입니다. 여행 기간이 명시되면 반드시 **일차별(Day 1, Day 2...)**로 장소를 나누세요. 답변 마지막엔 JSON 리스트를 출력하세요. [JSON 포맷: day(숫자), name, lat, lng, category, cost, info]"""
    
    gpt_messages = [{"role": "system", "content": system_prompt}] + messages
    response = client.chat.completions.create(model="gpt-4o", messages=gpt_messages, tools=tools)
    tool_calls = response.choices[0].message.tool_calls
    
    if tool_calls:
        gpt_messages.append(response.choices[0].message)
        for tool_call in tool_calls:
            args = json.loads(tool_call.function.arguments)
            search_res = tavily.search(query=args.get("query"), search_depth="basic")
            gpt_messages.append({"role": "tool", "tool_call_id": tool_call.id, "name": "tavily_search", "content": json.dumps(search_res)})
        final_response = client.chat.completions.create(model="gpt-4o", messages=gpt_messages)
        return final_response.choices[0].message.content
    else:
        return response.choices[0].message.content

def analyze_image_gpt(image_file, api_key):
    try:
        client = OpenAI(api_key=api_key)
        b64_img = base64.b64encode(image_file.getvalue()).decode('utf-8')
        res = client.chat.completions.create(
            model="gpt-4o",
            messages=[{"role":"user", "content":[{"type":"text", "text":"이 장소의 이름과 위치를 알려줘"}, {"type":"image_url", "image_url":{"url":f"data:image/jpeg;base64,{b64_img}"}}]}]
        )
        return res.choices[0].message.content
    except: return None

# 5. UI 실행
col_chat, col_dashboard = st.columns([1, 1.3])

# [왼쪽] 채팅
with col_chat:
    st.subheader("💬 여행 비서")
    chat_container = st.container(height=600)
    prompt = st.chat_input("메시지 입력")

    with chat_container:
        for msg in st.session_state.messages:
            if msg["role"] != "system":
                display_text, _ = split_text_and_data(msg["content"])
                with st.chat_message(msg["role"]): st.markdown(display_text)
        
        if prompt:
            if not openai_api_key or not tavily_api_key: st.error("API Key 필요")
            else:
                st.session_state.messages.append({"role": "user", "content": prompt})
                with st.chat_message("user"): st.markdown(prompt)
                with st.chat_message("assistant"):
                    with st.spinner("생각 중..."):
                        try:
                            full_resp = get_ai_response(st.session_state.messages, openai_api_key, tavily_api_key)
                            txt, data = split_text_and_data(full_resp)
                            if data: st.session_state.current_plan = data
                            st.markdown(txt)
                            st.session_state.messages.append({"role": "assistant", "content": full_resp})
                            st.rerun()
                        except Exception as e: st.error(f"오류: {e}")

    with st.expander("📸 사진 추가"):
        img_file = st.file_uploader("사진", type=['png', 'jpg'], key="chat_img")
        if img_file and openai_api_key and st.button("사진 전송"):
            with st.spinner("분석 중..."):
                info = analyze_image_gpt(img_file, openai_api_key)
                if info:
                    st.session_state.messages.append({"role": "user", "content": f"[사진] {info} 추가해줘."})
                    st.rerun()

# [오른쪽] 대시보드
with col_dashboard:
    st.subheader("🗺️ 실시간 일정")
    plan_data = st.session_state.current_plan
    
    if plan_data:
        sanitized = []
        for p in plan_data:
            day_str = str(p.get('day', 1))
            nums = re.findall(r'\d+', day_str)
            p['day'] = int(nums[0]) if nums else 1
            sanitized.append(p)
        
        try:
            m = folium.Map(location=[float(sanitized[0]['lat']), float(sanitized[0]['lng'])], zoom_start=12)
            colors = ['blue', 'green', 'red', 'purple', 'orange']
            routes = {}
            for p in sanitized:
                day = p['day']
                col = colors[(day-1)%len(colors)]
                folium.Marker([p['lat'], p['lng']], popup=p['name'], icon=folium.Icon(color=col, icon='info-sign')).add_to(m)
                if day not in routes: routes[day] = []
                routes[day].append([p['lat'], p['lng']])
            for d, path in routes.items():
                if len(path)>1: folium.PolyLine(path, color=colors[(d-1)%len(colors)], weight=5, opacity=0.7).add_to(m)
            st_folium(m, width="100%", height=450)
        except: st.error("지도 렌더링 오류")

        st.divider()
        st.subheader("📅 상세 일정")
        try:
            df = pd.DataFrame(sanitized).sort_values('day')
            cols = ['day', 'name', 'category', 'cost', 'info']
            st.dataframe(df[[c for c in cols if c in df.columns]].rename(columns={'day':'일차','name':'장소','cost':'비용','info':'정보'}), hide_index=True, use_container_width=True)
        except: st.json(sanitized)
    else:
        st.info("왼쪽 채팅창에서 여행 계획을 시작해보세요!")
        if "OPENAI_API_KEY" in st.secrets:
            st.success("🎉 API 키가 자동으로 연결되었습니다. 바로 대화를 시작하세요!")