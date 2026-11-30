import { useEffect, useState } from "react";
import { api } from "../api.js";
import { toast } from "../toast.js";
import Modal from "./Modal.jsx";

const MAX_LEN = 6000;

function clampTemp(v) {
  const n = Number(v);
  if (Number.isNaN(n)) return 0.25;
  return Math.min(1.5, Math.max(0, n));
}

function clampTokens(v) {
  const n = parseInt(v, 10);
  if (Number.isNaN(n)) return 500;
  return Math.min(2000, Math.max(64, n));
}

export default function GptPromptsModal({ onClose }) {
  const [enhance, setEnhance] = useState("");
  const [rewrite, setRewrite] = useState("");
  const [enhanceDefault, setEnhanceDefault] = useState("");
  const [rewriteDefault, setRewriteDefault] = useState("");
  const [enhanceCustom, setEnhanceCustom] = useState(false);
  const [rewriteCustom, setRewriteCustom] = useState(false);
  const [enhanceTemp, setEnhanceTemp] = useState(0.25);
  const [rewriteTemp, setRewriteTemp] = useState(0.35);
  const [enhanceTokens, setEnhanceTokens] = useState(500);
  const [rewriteTokens, setRewriteTokens] = useState(600);
  const [enhanceTempDefault, setEnhanceTempDefault] = useState(0.25);
  const [rewriteTempDefault, setRewriteTempDefault] = useState(0.35);
  const [enhanceTokensDefault, setEnhanceTokensDefault] = useState(500);
  const [rewriteTokensDefault, setRewriteTokensDefault] = useState(600);
  const [chatModel, setChatModel] = useState("openai/gpt-4o-mini");
  const [chatModelDefault, setChatModelDefault] = useState("openai/gpt-4o-mini");
  const [chatModelChoices, setChatModelChoices] = useState(["openai/gpt-4o-mini", "openai/gpt-4o"]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  function applyPayload(data) {
    setEnhanceDefault(data.enhance_default || "");
    setRewriteDefault(data.rewrite_default || "");
    setEnhanceCustom(Boolean(data.enhance_is_custom));
    setRewriteCustom(Boolean(data.rewrite_is_custom));
    setEnhance(data.enhance_system || data.enhance_default || "");
    setRewrite(data.rewrite_system || data.rewrite_default || "");
    setEnhanceTemp(clampTemp(data.enhance_temperature ?? data.enhance_temperature_default ?? 0.25));
    setRewriteTemp(clampTemp(data.rewrite_temperature ?? data.rewrite_temperature_default ?? 0.35));
    setEnhanceTokens(clampTokens(data.enhance_max_tokens ?? data.enhance_max_tokens_default ?? 500));
    setRewriteTokens(clampTokens(data.rewrite_max_tokens ?? data.rewrite_max_tokens_default ?? 600));
    setEnhanceTempDefault(clampTemp(data.enhance_temperature_default ?? 0.25));
    setRewriteTempDefault(clampTemp(data.rewrite_temperature_default ?? 0.35));
    setEnhanceTokensDefault(clampTokens(data.enhance_max_tokens_default ?? 500));
    setRewriteTokensDefault(clampTokens(data.rewrite_max_tokens_default ?? 600));
    const choices = Array.isArray(data.chat_model_choices) && data.chat_model_choices.length
      ? data.chat_model_choices
      : ["openai/gpt-4o-mini", "openai/gpt-4o"];
    setChatModelChoices(choices);
    const defModel = data.chat_model_default || "openai/gpt-4o-mini";
    setChatModelDefault(defModel);
    setChatModel(data.chat_model || defModel);
  }

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const data = await api.getGptPrompts();
        if (cancelled) return;
        applyPayload(data);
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
        enhance_temperature: clampTemp(enhanceTemp),
        rewrite_temperature: clampTemp(rewriteTemp),
        enhance_max_tokens: clampTokens(enhanceTokens),
        rewrite_max_tokens: clampTokens(rewriteTokens),
        chat_model: chatModel,
      });
      applyPayload(data);
      toast("Настройки GPT сохранены — только для вашего аккаунта");
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function resetBoth() {
    setBusy(true);
    try {
      const data = await api.saveGptPrompts({
        reset_enhance: true,
        reset_rewrite: true,
        reset_knobs: true,
        reset_model: true,
      });
      applyPayload(data);
      toast("Сброшено к стандартным промптам и параметрам");
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title="Настройки GPT (личные)" onClose={onClose} wide>
      <p className="small text-muted mb-3">
        Инструкции и параметры чата для галочек «автоулучшение» / «при блокировках». Только ваш аккаунт.
        Модель — кто переписывает текст (не модель картинки). Температура ниже = ближе к исходному тексту.
      </p>
      {loading ? (
        <p className="small text-muted">Загрузка…</p>
      ) : (
        <form onSubmit={save}>
          <div className="mb-3">
            <label className="form-label mb-1">Chat-модель для улучшения / переписи</label>
            <select
              className="form-select"
              value={chatModel}
              onChange={(e) => setChatModel(e.target.value)}
              disabled={busy}
            >
              {chatModelChoices.map((id) => (
                <option key={id} value={id}>
                  {id}
                  {id === chatModelDefault ? " (дефолт сервера)" : ""}
                </option>
              ))}
            </select>
            <div className="form-text">
              Сейчас на сервере по умолчанию часто стоит <code>gpt-4o-mini</code> — дёшево, но тупее на
              неоднозначных фразах. Для аккуратности попробуй <code>openai/gpt-4o</code> или{" "}
              <code>openai/gpt-4.1</code>.
            </div>
          </div>
          <div className="mb-3">
            <div className="d-flex justify-content-between align-items-baseline gap-2">
              <label className="form-label mb-1">Улучшение промпта</label>
              <span className="small text-muted">{enhanceCustom ? "свой" : "стандарт"}</span>
            </div>
            <textarea
              className="form-control font-monospace small"
              rows={5}
              maxLength={MAX_LEN}
              value={enhance}
              onChange={(e) => setEnhance(e.target.value.slice(0, MAX_LEN))}
              spellCheck={false}
              required
            />
            <div className="form-text mb-2">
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
            <div className="row g-2">
              <div className="col-6">
                <label className="form-label small mb-0">Temperature</label>
                <input
                  className="form-control form-control-sm"
                  type="number"
                  min={0}
                  max={1.5}
                  step={0.05}
                  value={enhanceTemp}
                  onChange={(e) => setEnhanceTemp(e.target.value)}
                />
                <div className="form-text">дефолт {enhanceTempDefault}</div>
              </div>
              <div className="col-6">
                <label className="form-label small mb-0">max_tokens</label>
                <input
                  className="form-control form-control-sm"
                  type="number"
                  min={64}
                  max={2000}
                  step={50}
                  value={enhanceTokens}
                  onChange={(e) => setEnhanceTokens(e.target.value)}
                />
                <div className="form-text">дефолт {enhanceTokensDefault}</div>
              </div>
            </div>
          </div>

          <div className="mb-3">
            <div className="d-flex justify-content-between align-items-baseline gap-2">
              <label className="form-label mb-1">Перепись при блокировке фильтра</label>
              <span className="small text-muted">{rewriteCustom ? "свой" : "стандарт"}</span>
            </div>
            <textarea
              className="form-control font-monospace small"
              rows={5}
              maxLength={MAX_LEN}
              value={rewrite}
              onChange={(e) => setRewrite(e.target.value.slice(0, MAX_LEN))}
              spellCheck={false}
              required
            />
            <div className="form-text mb-2">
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
            <div className="row g-2">
              <div className="col-6">
                <label className="form-label small mb-0">Temperature</label>
                <input
                  className="form-control form-control-sm"
                  type="number"
                  min={0}
                  max={1.5}
                  step={0.05}
                  value={rewriteTemp}
                  onChange={(e) => setRewriteTemp(e.target.value)}
                />
                <div className="form-text">дефолт {rewriteTempDefault}</div>
              </div>
              <div className="col-6">
                <label className="form-label small mb-0">max_tokens</label>
                <input
                  className="form-control form-control-sm"
                  type="number"
                  min={64}
                  max={2000}
                  step={50}
                  value={rewriteTokens}
                  onChange={(e) => setRewriteTokens(e.target.value)}
                />
                <div className="form-text">дефолт {rewriteTokensDefault}</div>
              </div>
            </div>
          </div>

          <div className="d-flex flex-wrap gap-2">
            <button className="btn btn-primary" disabled={busy}>
              {busy ? "Сохраняем…" : "Сохранить"}
            </button>
            <button type="button" className="btn btn-outline-secondary" disabled={busy} onClick={resetBoth}>
              Сбросить всё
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
