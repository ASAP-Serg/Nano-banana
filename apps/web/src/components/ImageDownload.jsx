import { useState } from "react";
import { IconDownload } from "../icons.jsx";
import { downloadImage } from "../toast.js";

export default function ImageDownload({ url, prompt, compact = false }) {
  const [format, setFormat] = useState("png");
  const [busy, setBusy] = useState(false);

  async function handleDownload() {
    setBusy(true);
    try {
      await downloadImage(url, prompt, format);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="d-inline-flex gap-1" role="group" aria-label="Скачивание изображения">
      <select className="form-select form-select-sm w-auto" aria-label="Формат скачивания"
        value={format} onChange={(event) => setFormat(event.target.value)} disabled={busy}>
        <option value="png">PNG</option>
        <option value="jpg">JPEG</option>
        <option value="webp">WebP</option>
        <option value="original">Оригинал</option>
      </select>
      <button type="button" disabled={busy} onClick={handleDownload}
        className={compact ? "btn btn-sm btn-icon-only btn-download" : "btn btn-sm btn-success d-inline-flex align-items-center gap-2"}
        title="Скачать" aria-label="Скачать изображение">
        <IconDownload />{!compact && "Скачать"}
      </button>
    </div>
  );
}
