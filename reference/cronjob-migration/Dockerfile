FROM python:3.12-slim

# 로그가 버퍼 없이 바로 stdout으로 출력되게 (컨테이너 로깅 필수)
ENV PYTHONUNBUFFERED=1

WORKDIR /app

# 1. 의존성 먼저 복사하고 설치한다. (레이어는 캐싱 - concept03 참고)
COPY app/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 2. 앱 코드 복사
COPY app/ .

# 3. 실행 (직접 실행 -> __name__ == "__main__" -> main() 실행)
CMD ["python", "main.py"]