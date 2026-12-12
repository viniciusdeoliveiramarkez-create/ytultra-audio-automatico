import glob
import os
import shutil
import tempfile

from flask import Flask, render_template, request, jsonify, send_file
import yt_dlp

app = Flask(__name__)


def format_size(bytes_size):
    if not bytes_size:
        return "N/A"
    for unit in ["B", "KB", "MB", "GB"]:
        if bytes_size < 1024:
            return f"{bytes_size:.2f} {unit}"
        bytes_size /= 1024
    return f"{bytes_size:.2f} TB"


def format_duration(seconds):
    if not seconds:
        return "00:00"
    mins, secs = divmod(int(seconds), 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/info", methods=["POST"])
def video_info():
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()
    if not url:
        return jsonify({"error": "Por favor, insira uma URL válida."}), 400

    try:
        with yt_dlp.YoutubeDL({
            "quiet": True, "no_warnings": True, "skip_download": True
        }) as ydl:
            info = ydl.extract_info(url, download=False)

        heights = sorted({
            f.get("height") for f in info.get("formats", [])
            if f.get("vcodec") != "none" and f.get("height")
        }, reverse=True)

        video_formats = []
        for height in heights[:12]:
            label = "4K" if height >= 2160 else "2K" if height >= 1440 else f"{height}p"
            video_formats.append({
                "format_id": f"video_height_{height}",
                "quality": label,
                "height": height,
                "ext": "MP4",
                "size": "Variável",
                "has_audio": True,
            })

        audio_formats, seen_audio = [], set()
        for f in info.get("formats", []):
            if f.get("acodec") in (None, "none") or f.get("vcodec") != "none":
                continue
            abr, ext = f.get("abr"), f.get("ext", "m4a")
            key = (round(abr or 0), ext)
            if key in seen_audio:
                continue
            seen_audio.add(key)
            audio_formats.append({
                "format_id": f.get("format_id"),
                "quality": f"{int(abr)} kbps" if abr else "Áudio",
                "abr": abr or 0,
                "ext": ext,
                "size": format_size(f.get("filesize") or f.get("filesize_approx")),
                "has_audio": True,
            })
        audio_formats.sort(key=lambda x: x["abr"], reverse=True)

        return jsonify({
            "title": info.get("title", "Vídeo"),
            "thumbnail": info.get("thumbnail", ""),
            "duration": format_duration(info.get("duration")),
            "video_formats": video_formats,
            "audio_formats": audio_formats[:6],
        })
    except Exception as e:
        return jsonify({"error": f"Não foi possível obter os dados do vídeo: {str(e)}"}), 500


@app.route("/api/download")
def download_video():
    url = request.args.get("url", "").strip()
    format_id = request.args.get("format_id", "").strip()
    if not url or not format_id:
        return "Parâmetros inválidos.", 400

    temp_dir = tempfile.mkdtemp(prefix="ytultra_")
    output_template = os.path.join(temp_dir, "%(title).180B [%(id)s].%(ext)s")
    is_video = format_id.startswith("video_height_")

    if is_video:
        try:
            height = int(format_id.replace("video_height_", "", 1))
        except ValueError:
            shutil.rmtree(temp_dir, ignore_errors=True)
            return "Resolução inválida.", 400

        selected_format = (
            f"bestvideo[height<={height}]+bestaudio/"
            f"best[height<={height}]"
        )
        ydl_opts = {
            "format": selected_format,
            "merge_output_format": "mp4",
            "outtmpl": output_template,
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
        }
    else:
        ydl_opts = {
            "format": format_id,
            "outtmpl": output_template,
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
        }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.extract_info(url, download=True)

        candidates = [
            path for path in glob.glob(os.path.join(temp_dir, "*"))
            if os.path.isfile(path)
            and not path.endswith((".part", ".ytdl", ".json"))
        ]
        if not candidates:
            raise RuntimeError("O arquivo final não foi encontrado após o download.")

        downloaded_path = max(candidates, key=os.path.getsize)
        response = send_file(
            downloaded_path,
            as_attachment=True,
            download_name=os.path.basename(downloaded_path),
        )
        response.call_on_close(lambda: shutil.rmtree(temp_dir, ignore_errors=True))
        return response
    except Exception as e:
        shutil.rmtree(temp_dir, ignore_errors=True)
        message = str(e)
        if is_video and ("ffmpeg" in message.lower() or "postprocessing" in message.lower()):
            return (
                "Não foi possível juntar vídeo e áudio. Instale o FFmpeg no Windows, "
                "adicione-o ao PATH e reinicie o CMD. Detalhes: " + message
            ), 500
        return f"Erro ao baixar o arquivo: {message}", 500


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
