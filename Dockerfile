FROM python:3.13-slim
WORKDIR /srv
COPY requirements.txt .
# 楽譜読み取りのモデルも、ここで取り込んでおく
RUN pip install --no-cache-dir -r requirements.txt && homr --init
COPY app app
RUN useradd --create-home --uid 1000 app
ENV DATA_DIR=/data SECURE_COOKIES=1 PYTHONUNBUFFERED=1 HOME=/home/app
VOLUME /data
EXPOSE 8000
# 保存領域は root 所有で渡されることがあるので、持ち主を直してから一般ユーザーで動かす
CMD ["sh", "-c", "mkdir -p /data && chown -R app:app /data && exec setpriv --reuid=app --regid=app --init-groups uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --timeout-keep-alive 120 --proxy-headers --forwarded-allow-ips='*'"]
