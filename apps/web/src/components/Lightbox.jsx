import { useEffect, useState } from "react";
import { isSafeMediaUrl } from "../toast.js";
import ImageDownload from "./ImageDownload.jsx";

function LightboxImage({ url, previewUrl, onSize }) {
  const [status, setStatus] = useState("loading");
  const [attempt, setAttempt] = useState(0);

  return (
    <>
      {previewUrl && status !== "ready" && <img src={previewUrl} alt="" fetchPriority="high" />}
      {status === "loading" && <div className="lightbox-loading" role="status">Загрузка оригинала…</div>}
      {status === "error" ? (
        <div className="lightbox-loading" role="status">
          Оригинал не загрузился. {" "}
          <button type="button" className="btn btn-sm btn-light" onClick={() => {
            setStatus("loading");
            setAttempt((value) => value + 1);
          }}>Повторить</button>
        </div>
      ) : (
        <img key={attempt} src={url} alt="" decoding="async" fetchPriority={previewUrl ? "auto" : "high"}
          style={{ visibility: status === "ready" ? "visible" : "hidden" }}
          onLoad={({ currentTarget }) => {
            onSize({ url, width: currentTarget.naturalWidth, height: currentTarget.naturalHeight });
            setStatus("ready");
          }} onError={() => setStatus("error")} />
      )}
    </>
  );
}

export default function Lightbox({ items, index, onClose, onIndex, showPreviews, onLoadMore, loadingMore }) {
  const [size, setSize] = useState(null);
  const item = items[index];
  const safeUrl = item?.result_url && isSafeMediaUrl(item.result_url) ? item.result_url : "";

  useEffect(() => {
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (e) => {
      if (e.target instanceof HTMLSelectElement) return;
      if (e.key === "Escape") onClose();
      if (e.key === "ArrowLeft") onIndex(Math.max(0, index - 1));
      if (e.key === "ArrowRight") {
        if (index < items.length - 1) onIndex(index + 1);
        else if (!loadingMore) onLoadMore?.();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = prev;
      window.removeEventListener("keydown", onKey);
    };
  }, [index, items.length, onClose, onIndex, onLoadMore, loadingMore]);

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
          {safeUrl ? <LightboxImage key={safeUrl} url={safeUrl} onSize={setSize} previewUrl={showPreviews ? `${safeUrl}?preview=1` : ""} /> : <div>Изображение недоступно</div>}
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
          <span>{index + 1} / {items.length}{onLoadMore ? "+" : ""}</span>
          <button
            type="button"
            className="btn btn-sm btn-light"
            disabled={index === items.length - 1 && (!onLoadMore || loadingMore)}
            onClick={() => index < items.length - 1 ? onIndex(index + 1) : onLoadMore?.()}
          >
            {index === items.length - 1 && loadingMore ? "Загрузка…" : "Дальше ›"}
          </button>
          {size?.url === safeUrl && <span>{size.width} × {size.height} пикс.</span>}
          {safeUrl && <ImageDownload url={safeUrl} prompt={item.prompt} />}
        </div>
      </div>
    </div>
  );
}
