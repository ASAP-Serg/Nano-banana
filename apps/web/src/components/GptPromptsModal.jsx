import { useEffect, useState } from "react";
import { api } from "../api.js";
import { toast } from "../toast.js";
import Modal from "./Modal.jsx";

const MAX_LEN = 6000;

export default function GptPromptsModal({ onClose }) {
  const [enhance, setEnhance] = useState("");
  const [rewrite, setRewrite] = useState("");
  const [enhanceDefault, setEnhanceDefault] = useState("");
  const [rewriteDefault, setRewriteDefault] = useState("");
  const [enhanceCustom, setEnhanceCustom] = useState(false);
  const [rewriteCustom, setRewriteCustom] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const data = await api.getGptPrompts();
        if (cancelled) return;
        setEnhanceDefault(data.enhance_default || "");
        setRewriteDefault(data.rewrite_default || "");
        setEnhanceCustom(Boolean(data.enhance_is_custom));
        setRewriteCustom(Boolean(data.rewrite_is_custom));
        setEnhance(data.enhance_system || data.enhance_default || "");
        setRewrite(data.rewrite_system || data.rewrite_default || "");
      } catch (err) {
        toast(err.message || "Не удалось загрузить GPT-промпты", "error");
        onClose?.();
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [onClose]);

  async function save(e) {
    e.preventDefault();
    setBusy(true);
    try {
      const data = await api.saveGptPrompts({
        enhance_system: enhance.slice(0, MAX_LEN),
        rewrite_system: rewrite.slice(0, MAX_LEN),
      });
      setEnhanceCustom(Boolean(data.enhance_is_custom));
      setRewriteCustom(Boolean(data.rewrite_is_custom));
      setEnhance(data.enhance_system || data.enhance_default || "");
      setRewrite(data.rewrite_system || data.rewrite_default || "");
      toast("GPT-промпты сохранены — только для вашего аккаунта");
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function resetBoth() {
    setBusy(true);
    try {
      const data = await api.saveGptPrompts({ reset_enhance: true, reset_rewrite: true });
      setEnhanceCustom(false);
      setRewriteCustom(false);
      setEnhance(data.enhance_default || "");
      setRewrite(data.rewrite_default || "");
      toast("Сброшено к стандартным промптам");
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title="Промпты GPT (личные)" onClose={onClose} wide>
      <p className="small text-muted mb-3">
        Это инструкции для GPT, когда включены галочки «автоулучшение» и «при блокировках». Правки только у
        вас — на других пользователей не влияют. Сервер обрезает опасные символы и всегда добавляет жёсткий
        хвост «вернуть только image prompt».
      </p>
      {loading ? (
        <p className="small text-muted">Загрузка…</p>
      ) : (
        <form onSubmit={save}>
          <div className="mb-3">
            <div className="d-flex justify-content-between align-items-baseline gap-2">
              <label className="form-label mb-1">Улучшение промпта</label>
              <span className="small text-muted">{enhanceCustom ? "свой" : "стандарт"}</span>
            </div>
            <textarea
              className="form-control font-monospace small"
              rows={6}
              maxLength={MAX_LEN}
              value={enhance}
              onChange={(e) => setEnhance(e.target.value.slice(0, MAX_LEN))}
              spellCheck={false}
              required
            />
            <div className="form-text">
              {enhance.length}/{MAX_LEN}
              <button
                type="button"
                className="btn btn-link btn-sm p-0 ms-2 align-baseline"
                disabled={busy}
                onClick={() => setEnhance(enhanceDefault)}
              >
                Подставить стандарт
              </button>
            </div>
          </div>
          <div className="mb-3">
            <div className="d-flex justify-content-between align-items-baseline gap-2">
              <label className="form-label mb-1">Перепись при блокировке фильтра</label>
              <span className="small text-muted">{rewriteCustom ? "свой" : "стандарт"}</span>
            </div>
            <textarea
              className="form-control font-monospace small"
              rows={6}
              maxLength={MAX_LEN}
              value={rewrite}
              onChange={(e) => setRewrite(e.target.value.slice(0, MAX_LEN))}
              spellCheck={false}
              required
            />
            <div className="form-text">
              {rewrite.length}/{MAX_LEN}
              <button
                type="button"
                className="btn btn-link btn-sm p-0 ms-2 align-baseline"
                disabled={busy}
                onClick={() => setRewrite(rewriteDefault)}
              >
                Подставить стандарт
              </button>
            </div>
          </div>
          <div className="d-flex flex-wrap gap-2">
            <button className="btn btn-primary" disabled={busy}>
              {busy ? "Сохраняем…" : "Сохранить"}
            </button>
            <button type="button" className="btn btn-outline-secondary" disabled={busy} onClick={resetBoth}>
              Сбросить оба
            </button>
            <button type="button" className="btn btn-outline-secondary" disabled={busy} onClick={onClose}>
              Закрыть
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}
