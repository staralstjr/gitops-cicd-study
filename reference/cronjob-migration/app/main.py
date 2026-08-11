import os
from datetime import datetime, timezone

import requests

def main() -> None:
    started = datetime.now(timezone.utc).isoformat()

    # 1. 환경변수 읽기 - K8s에서 ConfigMap/Secret으로 주입될 값
    message = os.environ.get("JOB_MESSAGE", "hello from cronjob")
    api_key = os.environ.get("DUMMY_API_KEY")
    key_status = f"SET (길이 {len(api_key)})" if api_key else "NOT SET"
    print(f"[{started}] job start — JOB_MESSAGE={message} / DUMMY_API_KEY={key_status}", flush=True)


    # ② 외부 네트워크 호출 — Pod가 나갈 수 있나 + 나가는 IP 확인
    resp = requests.get("https://checkip.amazonaws.com", timeout=10)
    resp.raise_for_status()
    print(f"[{started}] external call ok — 나가는 IP: {resp.text.strip()}", flush=True)

    # 3. 여기에 "실제 작업 로직"이 들어가는 자리 (읽는 사람이 자기 워크로드로 교체)
    print(f"[{started}] job done ✅", flush=True)


if __name__ == "__main__":
    main()