FROM python:3.13-slim

# The newest yt-dlp comes with every build. FFmpeg and Deno are among the package's own parts.
RUN useradd --create-home --uid 1000 user
COPY . /src
RUN pip install --no-cache-dir "/src" "yt-dlp[default,deno,curl-cffi]" && rm -rf /src

USER user
WORKDIR /home/user
ENV HOST=0.0.0.0 PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["video-download-api"]
