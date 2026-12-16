import { useEffect, useState } from "react";
import { downloadImage, isSafeMediaUrl } from "../toast.js";
import { IconDownload } from "../icons.jsx";

function LightboxImage({ url }) {
  const [status, setStatus] = useState("loading");
  const [attempt, setAttempt] = useState(0);

  if (status === "error") {
    return (
      <div role="status">
        Фото не загрузилось. {" "}
        <button type="button" className="btn btn-sm btn-light" onClick={() => {
          setStatus("loading");
          setAttempt((value) => value + 1);
        }}>Повторить</button>
      </div>
    );
  }

  return (
    <>
      {status === "loading" && <div className="lightbox-loading" role="status">Загрузка фото…</div>}
      <img key={attempt} src={url} alt="" decoding="async" fetchPriority="high"
        onLoad={() => setStatus("ready")} onError={() => setStatus("error")} />
    </>
  );
}

export default function Lightbox({ items, index, onClose, onIndex }) {
  const item = items[index];
  const safeUrl = item?.result_url && isSafeMediaUrl(item.result_url) ? item.result_url : "";

  useEffect(() => {
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
      if (e.key === "ArrowLeft") onIndex(Math.max(0, index - 1));
      if (e.key === "ArrowRight") onIndex(Math.min(items.length - 1, index + 1));
    };
    window.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = prev;
      window.removeEventListener("keydown", onKey);
    };
  }, [index, items.length, onClose, onIndex]);

  if (!item) return null;

  return (
    <div className="fullscreen-image-modal" role="dialog" aria-modal="true" aria-label="Просмотр изображений" onClick={onClose}>
      <div
        className="lightbox-content"
        onClick={(e) => e.stopPropagation()}
      >
        <button type="button" className="btn btn-sm btn-light position-absolute fullscreen-close-btn" aria-label="Закрыть" onClick={onClose}>
          ×
        </button>
        <div className="lightbox-stage">
          {safeUrl ? <LightboxImage key={safeUrl} url={safeUrl} /> : <div>Изображение недоступно</div>}
        </div>
        {item.prompt && (
          <div className="lightbox-prompt" tabIndex={0} aria-label="Промпт">{item.prompt}</div>
        )}
        <div className="lightbox-controls">
          <button
            type="button"
            className="btn btn-sm btn-light"
            disabled={index === 0}
            onClick={() => onIndex(index - 1)}
          >
            ‹ Назад
          </button>
          <span>{index + 1} / {items.length}</span>
          <button
            type="button"
            className="btn btn-sm btn-light"
            disabled={index === items.length - 1}
            onClick={() => onIndex(index + 1)}
          >
            Дальше ›
          </button>
          {safeUrl && <button type="button" className="btn btn-sm btn-success d-inline-flex align-items-center gap-2" onClick={() => downloadImage(safeUrl, item.prompt)}>
            <IconDownload />
            Скачать
          </button>}
        </div>
      </div>
    </div>
  );
}
