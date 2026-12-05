"""한국과 세계의 청년 고용 탐색 AI 대시보드 Flask 애플리케이션 엔트리포인트."""

from __future__ import annotations

from flask import Flask, Response, jsonify, render_template, request

import config
from services.chatbot_agent import generate_chat_reply
from services.stats_engine import stats_engine


def create_app() -> Flask:
    """Flask 앱 팩토리 및 라우트 등록."""
    flask_app = Flask(
        __name__,
        static_folder=str(config.STATIC_DIR),
        template_folder=str(config.TEMPLATES_DIR),
    )
    flask_app.config.from_object(config.Config)
    # Flask 3.x 한글 UTF-8 직렬화 보장
    flask_app.json.ensure_ascii = False

    @flask_app.route("/", methods=["GET"])
    def index() -> str:
        """메인 2-Depth 대시보드 화면 렌더링."""
        return render_template(
            "index.html",
            kor_baseline=stats_engine.kor_baseline,
            oecd_average=stats_engine.oecd_average,
        )

    @flask_app.route("/api/overview", methods=["GET"])
    def api_overview() -> tuple[Response, int] | Response:
        """세계 지도 Choropleth 및 소형국 마커용 43개국 요약 지표 반환."""
        metric_param = request.args.get("metric", "employment")
        try:
            canonical_metric, _ = stats_engine.resolve_metric_col(metric_param)
            countries = stats_engine.get_overview(metric=canonical_metric)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        return jsonify({
            "metric": canonical_metric,
            "count": len(countries),
            "kor_baseline": stats_engine.kor_baseline,
            "oecd_average": stats_engine.oecd_average,
            "countries": countries,
        })

    @flask_app.route("/api/country/<string:iso_code>", methods=["GET"])
    def api_country_detail(iso_code: str) -> tuple[Response, int] | Response:
        """특정 국가(ISO-3) 거시·직무군·세부직무 상세 JSON 반환 (미존재 시 404)."""
        detail = stats_engine.get_country_detail(iso_code)
        if detail is None:
            return (
                jsonify({
                    "error": f"지원하지 않거나 존재하지 않는 국가 코드입니다: {iso_code}",
                    "iso_code": iso_code,
                }),
                404,
            )
        return jsonify(detail)

    @flask_app.route("/api/chat", methods=["POST"])
    def api_chat() -> tuple[Response, int] | Response:
        """3-Way 하이브리드(공식통계 RAG + Pandas 연산 + Serper 실시간 검색) AI 챗봇 엔드포인트."""
        payload = request.get_json(silent=True) or {}
        message = str(payload.get("message") or "").strip()
        if not message:
            return (
                jsonify({
                    "error": "질문 내용(message)이 비어 있습니다.",
                    "reply": "질문 내용을 입력해 주세요.",
                    "used_tools": [],
                    "sources": [],
                }),
                400,
            )

        active_country = str(payload.get("active_country") or "KOR").strip().upper()
        raw_history = payload.get("history")
        history = raw_history[-8:] if isinstance(raw_history, list) else []

        result = generate_chat_reply(
            user_message=message,
            active_country=active_country,
            history=history,
        )
        return jsonify({
            "reply": result.get("reply", ""),
            "used_tools": result.get("used_tools", []),
            "sources": result.get("sources", []),
        })

    return flask_app


def print_startup_diagnostics() -> list[str]:
    """서버 시작 시 .env API 키 및 로컬 인덱스 상태를 콘솔에 명확히 안내한다."""
    warnings = config.get_env_readiness_warnings()
    if warnings:
        print("=" * 72, flush=True)
        print("[STARTUP NOTICE] 시연 환경 사전 점검 안내:", flush=True)
        for msg in warnings:
            print(f"  - {msg}", flush=True)
        print("=" * 72, flush=True)
    else:
        print(
            "[STARTUP OK] .env API 키(GEMINI/SERPER), 43개국 표준 CSV 및 로컬 Vector DB 준비 완료.",
            flush=True,
        )
    return warnings


app = create_app()
print_startup_diagnostics()


if __name__ == "__main__":
    print("[SERVER] 대시보드 실행 주소: http://127.0.0.1:5000", flush=True)
    app.run(host="127.0.0.1", port=5000, debug=True)
