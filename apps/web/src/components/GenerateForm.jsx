import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";
import { GROUP_LABELS, PROVIDER_BADGE, fileToDataUrl, toast } from "../toast.js";
import AspectPicker from "./AspectPicker.jsx";
import { OPTION_LABELS, imageOptionLabel } from "../imageOptions.js";
import GptPromptsModal from "./GptPromptsModal.jsx";

const GROUP_ORDER = ["bananalab", "replicate", "openrouter"];

const MAX_REF_COUNT = 4;
const MAX_REF_BYTES = 20 * 1024 * 1024;
const MAX_PROMPT_LENGTH = 8000;
export function settingsForModel(parameters, resolution, aspect, saved = {}) {
  const resolutions = parameters?.resolutions || [];
  const aspects = parameters?.aspects || ["1:1"];
  const options = Object.fromEntries(Object.entries(parameters?.options || {}).map(([name, values]) =>
    [name, values.includes(saved[name]) ? saved[name] : values[0]]
  ));
  if (options.background === "transparent" && !["png", "webp"].includes(options.output_format)) {
    options.background = "auto";
  }
  if (parameters?.compression_formats?.includes(options.output_format) && saved.output_compression != null && saved.output_compression !== "") {
    options.output_compression = String(saved.output_compression);
  }
  return {
    resolution: resolutions.includes(resolution) ? resolution : resolutions[0] || "auto",
    aspect_ratio: aspects.includes(aspect) ? aspect : aspects[0],
    image_options: options,
  };
}
const ALLOWED_REF_TYPES = new Set(["image/jpeg", "image/png", "image/webp", "image/bmp", "image/gif"]);

function modelHasKey(meta, keys) {
  const ready = typeof keys?.has_bananalab_key === "boolean";
  if (meta?.parameters?.serving === false) return false;
  if (!ready) return meta?.available !== false;
  const flag = {
    bananalab: Boolean(keys.has_bananalab_key),
    replicate: Boolean(keys.has_replicate_key),
    openrouter: Boolean(keys.has_openrouter_key),
  };
  const providers = meta?.providers || [];
  if (!providers.length) return flag.bananalab || flag.replicate || flag.openrouter;
  return providers.some((provider) => flag[provider]);
}

async function collectImageFiles(fileList) {
  const next = [];
  for (const file of fileList) {
    const type = (file.type || "").toLowerCase();
    if (!ALLOWED_REF_TYPES.has(type)) continue;
    if (file.size > MAX_REF_BYTES) {
      toast("Референс больше 20MB — пропущен", "error");
      continue;
    }
    next.push({ id: crypto.randomUUID(), dataUrl: await fileToDataUrl(file), name: file.name });
  }
  return next;
}

/** Screenshots often land in clipboardData.items, not .files */
function imageFilesFromClipboardEvent(e) {
  const out = [];
  const seen = new Set();
  const items = e.clipboardData?.items;
  if (items) {
    for (const item of items) {
      if (item.kind !== "file" || !item.type?.startsWith("image/")) continue;
      const file = item.getAsFile();
      if (!file || seen.has(file)) continue;
      seen.add(file);
      out.push(file);
    }
  }
  if (!out.length && e.clipboardData?.files?.length) {
    for (const file of e.clipboardData.files) {
      if (file?.type?.startsWith("image/")) out.push(file);
    }
  }
  return out;
}

function PromptField({ id, label, rows, value, onChange, length, limit, required }) {
  const excess = length - limit;
  const overLimit = excess > 0;
  return (
    <div className="mb-3">
      <label className="form-label" htmlFor={id}>{label}</label>
      <textarea
        id={id}
        name={id}
        className={`form-control${overLimit ? " is-invalid" : ""}`}
        rows={rows}
        required={required}
        aria-invalid={overLimit || undefined}
        aria-describedby={`${id}-count`}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
      <div id={`${id}-count`} className={`form-text text-end${overLimit ? " text-danger" : ""}`}>
        {length.toLocaleString("ru-RU")} / {limit.toLocaleString("ru-RU")} симв.
        {overLimit && ` · Сократите на ${excess.toLocaleString("ru-RU")} симв.`}
      </div>
    </div>
  );
}

const GenerateForm = forwardRef(function GenerateForm({
  user,
  models,
  defaultModel,
  keys = {},
  busy,
  onGenerate,
  onNeedLogin,
  onNeedKeys,
}, ref) {
  const [mode, setMode] = useState("text-to-image");
  const [mosaicKind, setMosaicKind] = useState("direct");
  const [mosaicRefs, setMosaicRefs] = useState([null, null, null, null]);
  const modeRef = useRef(mode);
  modeRef.current = mode;
  const canMosaic = Boolean(user?.is_operator || user?.is_admin);
  const [modelName, setModelName] = useState(() => localStorage.getItem("nb_model") || defaultModel || "nano-banana-pro");
  const [prompt, setPrompt] = useState("");
  const [imageOptions, setImageOptions] = useState({});
  const [rewrite, setRewrite] = useState(() => localStorage.getItem("nb_rewrite") === "1");
  const [enhance, setEnhance] = useState(() => localStorage.getItem("nb_enhance") === "1");
  const [showGptPrompts, setShowGptPrompts] = useState(false);
  const [resolution, setResolution] = useState("1K");
  const [aspect, setAspect] = useState("1:1");
  const [modelOpen, setModelOpen] = useState(false);
  const supportsRefs = models[modelName]?.parameters?.references !== false;
  const [refs, setRefs] = useState([]);
  const [dragId, setDragId] = useState(null);

  useEffect(() => {
    if (!localStorage.getItem("nb_model") && defaultModel) setModelName(defaultModel);
  }, [defaultModel]);

  useEffect(() => {
    if (!models || Object.keys(models).length === 0) return;
    if (typeof keys.has_bananalab_key !== "boolean") return;
    if (models[modelName] && modelHasKey(models[modelName], keys)) return;
    const ids = Object.keys(models);
    const fallback =
      ids.find((id) => modelHasKey(models[id], keys)) ||
      (models[defaultModel] ? defaultModel : ids[0]);
    if (!fallback || fallback === modelName) return;
    if (models[fallback]?.parameters?.references === false) setMode("text-to-image");
    setModelName(fallback);
    localStorage.setItem("nb_model", fallback);
  }, [models, modelName, defaultModel, keys]);

  useEffect(() => {
    if (!modelOpen) return undefined;
    const close = () => {
      setModelOpen(false);
    };
    window.addEventListener("click", close);
    return () => window.removeEventListener("click", close);
  }, [modelOpen]);

  // Single capture listener — do not also put onPaste on drop zones (that doubled refs).
  useEffect(() => {
    const onPaste = (e) => {
      const files = imageFilesFromClipboardEvent(e);
      if (!files.length || !supportsRefs) return;
      e.preventDefault();
      e.stopPropagation();
      void (async () => {
        const extra = await collectImageFiles(files);
        if (!extra.length) return;
        if (modeRef.current === "mosaic") {
          setMosaicRefs((prev) => {
            const next = [...prev];
            let cursor = 0;
            for (const file of extra) {
              while (cursor < next.length && next[cursor]) cursor += 1;
              if (cursor >= next.length) break;
              next[cursor] = file;
              cursor += 1;
            }
            return next;
          });
          return;
        }
        setRefs((prev) => [...prev, ...extra].slice(0, MAX_REF_COUNT));
        setMode("image-to-image");
      })();
    };
    window.addEventListener("paste", onPaste, true);
    return () => window.removeEventListener("paste", onPaste, true);
  }, [supportsRefs]);

  useImperativeHandle(ref, () => ({
    applyGeneration(gen, { modelOverride } = {}) {
      // Prefer the user's original text — never paste the GPT rewrite into the form.
      setPrompt(gen.original_prompt || gen.prompt || "");
      setImageOptions(gen.image_options || {});
      setResolution(gen.resolution || "1K");
      setAspect(gen.aspect_ratio || "1:1");
      const nextModel = modelOverride || gen.model_name;
      if (nextModel) {
        setModelName(nextModel);
        localStorage.setItem("nb_model", nextModel);
      }
      const urls = Array.isArray(gen.reference_images) ? gen.reference_images : [];
      const mosaic =
        gen.generation_mode === "mosaic" ||
        gen.mosaic ||
        !!gen.mosaic_kind ||
        /virtual try-on|IMAGE 1 so the person|high-end commercial fashion photograph/i.test(gen.prompt || "");
      if (mosaic) {
        const slots = [null, null, null, null];
        urls.slice(0, 4).forEach((url, index) => {
          slots[index] = { id: crypto.randomUUID(), dataUrl: url, name: "ref" };
        });
        setMosaicRefs(slots);
        const kind = ["combo", "synthetic", "synthetic_combo"].includes(gen.mosaic_kind)
          ? gen.mosaic_kind
          : urls.length >= 4
            ? "synthetic_combo"
            : urls.length === 3
              ? "combo"
              : "direct";
        setMosaicKind(kind);
        setMode("mosaic");
        setPrompt("");
      } else {
        setRefs(urls.slice(0, MAX_REF_COUNT).map((url) => ({ id: crypto.randomUUID(), dataUrl: url, name: "ref" })));
        const acceptsRefs = models[nextModel || modelName]?.parameters?.references !== false;
        setMode(acceptsRefs && (urls.length || gen.generation_mode === "image-to-image") ? "image-to-image" : "text-to-image");
      }
      // Carry GPT toggles from the reused generation into the form + prefs.
      const nextEnhance = Boolean(gen.enhance_requested ?? gen.enhance_prompt);
      const nextRewrite = Boolean(gen.rewrite_requested ?? gen.rewrite_prompt);
      setEnhance(nextEnhance);
      setRewrite(nextRewrite);
      localStorage.setItem("nb_enhance", nextEnhance ? "1" : "0");
      localStorage.setItem("nb_rewrite", nextRewrite ? "1" : "0");
      toast("Форма заполнена параметрами генерации");
    },
  }));

  const modelEntry = models[modelName] || {};
  const parameters = modelEntry.parameters;
  const settings = settingsForModel(parameters, resolution, aspect, imageOptions);
  const needsRefs = mode === "image-to-image" && supportsRefs;
  const promptLength = Array.from(prompt.trim()).length;

  const grouped = {};
  Object.entries(models).forEach(([id, m]) => {
    if (m.parameters?.serving === false) return;
    const key = m.group || m.color || "other";
    (grouped[key] ||= []).push([id, m]);
  });
  const modelUnlocked = modelHasKey(modelEntry, keys);

  async function addFiles(files) {
    const extra = await collectImageFiles(files);
    if (!extra.length) return;
    setRefs((prev) => {
      const merged = [...prev, ...extra].slice(0, MAX_REF_COUNT);
      return merged;
    });
    setMode("image-to-image");
  }

  function reorderRefs(fromId, toId) {
    if (!fromId || !toId || fromId === toId) return;
    setRefs((prev) => {
      const next = [...prev];
      const from = next.findIndex((item) => item.id === fromId);
      const to = next.findIndex((item) => item.id === toId);
      if (from < 0 || to < 0) return prev;
      const [moved] = next.splice(from, 1);
      next.splice(to, 0, moved);
      return next;
    });
  }

  async function pasteMosaicClipboard() {
    try {
      if (!navigator.clipboard?.read) {
        toast("Этот браузер не отдаёт картинку из буфера по кнопке. Скопируй изображение и нажми Ctrl+V.", "error");
        return;
      }
      const items = await navigator.clipboard.read();
      const files = [];
      for (const item of items) {
        const type = item.types.find((t) => t.startsWith("image/"));
        if (!type) continue;
        const blob = await item.getType(type);
        files.push(new File([blob], "clipboard.png", { type: type || "image/png" }));
      }
      const extra = await collectImageFiles(files);
      if (!extra.length) {
        toast("В буфере нет изображения", "error");
        return;
      }
      setMosaicRefs((prev) => {
        const next = [...prev];
        let cursor = 0;
        for (const file of extra) {
          while (cursor < next.length && next[cursor]) cursor += 1;
          if (cursor >= next.length) break;
          next[cursor] = file;
          cursor += 1;
        }
        return next;
      });
    } catch (err) {
      toast(err.message || "Не удалось вставить изображение", "error");
    }
  }

  async function pasteRefs() {
    try {
      if (navigator.clipboard?.read) {
        const items = await navigator.clipboard.read();
        const files = [];
        for (const item of items) {
          const type = item.types.find((t) => t.startsWith("image/"));
          if (!type) continue;
          files.push(new File([await item.getType(type)], "clipboard.png", { type }));
        }
        if (files.length) await addFiles(files);
        else toast("В буфере нет изображения", "error");
      } else {
        toast("Вставка из буфера в этом браузере недоступна", "error");
      }
    } catch (err) {
      toast(err.message || "Не удалось вставить изображение", "error");
    }
  }

  async function onSubmit(e) {
    e.preventDefault();
    if (!user) {
      onNeedLogin();
      return;
    }
    if (!modelHasKey(models[modelName], keys)) {
      toast("Добавьте нужный API ключ в настройках", "warning");
      onNeedKeys?.();
      return;
    }
    if (!parameters?.serving) {
      toast("Выберите доступную модель", "warning");
      return;
    }
    if (mode !== "text-to-image" && !supportsRefs) {
      toast("Выберите модель с поддержкой референсов", "warning");
      return;
    }
    if (mode === "mosaic") {
      const slotCount = { direct: 2, combo: 3, synthetic: 3, synthetic_combo: 4 }[mosaicKind] || 2;
      const shots = mosaicRefs.slice(0, slotCount);
      if (shots.some((item) => !item?.dataUrl)) {
        toast("Заполните все фото этого режима, для синтетики нужна поза", "error");
        return;
      }
      await onGenerate({
        prompt: "mosaic",
        negative_prompt: null,
        generation_mode: "mosaic",
        mosaic_kind: mosaicKind,
        model_name: modelName,
        resolution: "1K",
        aspect_ratio: "9:16",
        image_options: {},
        rewrite_prompt: false,
        enhance_prompt: false,
        reference_images: shots.map((item) => item.dataUrl),
      });
      return;
    }
    if (promptLength > MAX_PROMPT_LENGTH) {
      e.currentTarget.elements.namedItem("generate-prompt")?.focus();
      toast("Сократите промпт до лимита, указанного под полем", "error");
      return;
    }
    const useRefs = mode === "image-to-image";
    await onGenerate({
      prompt,
      generation_mode: mode,
      model_name: modelName,
      ...settings,
      rewrite_prompt: rewrite,
      enhance_prompt: enhance,
      // Refs stay in UI across tabs; only this tab's Generate sends them.
      reference_images: useRefs ? refs.map((r) => r.dataUrl) : [],
    });
  }

  return (
    <div className="card shadow generate-form-card" id="generate-form">
      <div className="card-header">
        <h5 className="mb-0">Генерация изображения</h5>
      </div>
      <div className="card-body">
        <form onSubmit={onSubmit}>
          <div className="mb-3 btn-group w-100">
            <button
              type="button"
              className={`btn ${mode === "text-to-image" ? "btn-primary" : "btn-outline-primary"}`}
              onClick={() => setMode("text-to-image")}
            >
              Text-to-Image
            </button>
            <button
              type="button"
              className={`btn ${mode === "image-to-image" ? "btn-primary" : "btn-outline-primary"}`}
              disabled={!supportsRefs}
              onClick={() => setMode("image-to-image")}
            >
              Image-to-Image
            </button>
            {canMosaic && (
              <button
                type="button"
                className={`btn ${mode === "mosaic" ? "btn-primary" : "btn-outline-primary"}`}
                disabled={!supportsRefs}
                onClick={() => setMode("mosaic")}
              >
                Мозаика
              </button>
            )}
          </div>
          <div className="mb-3">
            <label className="form-label">Модель</label>
            <div className="custom-dropdown model-dropdown">
              <div
                className={`custom-dropdown-selected ${modelOpen ? "active" : ""}`}
                role="button"
                tabIndex={0}
                aria-haspopup="listbox"
                aria-expanded={modelOpen}
                onClick={(e) => {
                  e.stopPropagation();
                  setModelOpen((open) => !open);
                }}
              >
                <span className={`model-provider-badge model-badge-selected model-badge-${modelEntry.color || "replicate"}`}>
                  {PROVIDER_BADGE[modelEntry.color] || modelEntry.color || ""}
                </span>
                <span className="custom-dropdown-text">{modelEntry.display_name || modelName}</span>
                <span className="custom-dropdown-arrow">▾</span>
              </div>
              <div className={`custom-dropdown-menu model-dropdown-menu ${modelOpen ? "show" : ""}`} role="listbox">
                {GROUP_ORDER.filter((group) => grouped[group]?.length).map((group) => (
                  <div key={group} className="custom-dropdown-group">
                    <div className="custom-dropdown-group-label">{GROUP_LABELS[group] || group}</div>
                    {grouped[group].map(([id, m]) => {
                      const enabled = modelHasKey(m, keys);
                      return (
                        <button
                          type="button"
                          key={id}
                          role="option"
                          className={`custom-dropdown-item model-dropdown-item model-tone-${m.color || "replicate"} ${
                            id === modelName ? "selected" : ""
                          } ${enabled ? "" : "is-disabled"}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            if (!enabled) {
                              toast("Добавьте нужный API ключ в настройках", "warning");
                              onNeedKeys?.();
                              return;
                            }
                            if (m.parameters?.references === false) setMode("text-to-image");
                            setModelName(id);
                            localStorage.setItem("nb_model", id);
                            setModelOpen(false);
                          }}
                        >
                          <span className={`model-provider-badge model-badge-${m.color || "replicate"}`}>
                            {PROVIDER_BADGE[m.color] || m.color}
                          </span>
                          <span className="model-dropdown-item-copy">
                            <span className="model-dropdown-item-title">{m.display_name}</span>
                            {m.moonez_model ? (
                              <span className="model-dropdown-item-sub">{m.moonez_model}</span>
                            ) : null}
                          </span>
                          {!enabled && (
                            <span className="model-dropdown-item-lock" title="Нужен API ключ">
                              <i className="fas fa-lock" />
                            </span>
                          )}
                        </button>
                      );
                    })}
                  </div>
                ))}
              </div>
            </div>
            <small className="text-muted d-block mt-1">
              {modelUnlocked ? modelEntry.description : "Для этой модели нужен API ключ"}
            </small>
            <div className="model-provider-legend mt-2">
              {Object.entries(GROUP_LABELS).map(([key, label]) => (
                <span key={key} className={`model-legend-item model-legend-${key}`}>
                  {label}
                </span>
              ))}
            </div>
          </div>
          {needsRefs && (
            <div
              className={`mb-3 reference-drop-zone ${dragId ? "is-reordering" : ""}`}
              tabIndex={0}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault();
                if (e.dataTransfer.files?.length) addFiles(e.dataTransfer.files);
              }}
            >
              <p className="mb-2">Перетащите до 4 референсов, выберите файлы или вставьте из буфера. Можно менять местами.</p>
              <div className="d-flex gap-2 flex-wrap">
                <input className="form-control form-control-sm" type="file" accept="image/*" multiple onChange={(e) => addFiles(e.target.files)} />
                <button type="button" className="btn btn-sm btn-outline-secondary" onClick={pasteRefs}>
                  Вставить из буфера
                </button>
              </div>
              <div className="d-flex flex-wrap gap-2 mt-3">
                {refs.map((r, idx) => (
                  <div
                    key={r.id}
                    className={`reference-item ${dragId === r.id ? "dragging" : ""}`}
                    draggable
                    onDragStart={(e) => {
                      e.dataTransfer.effectAllowed = "move";
                      e.dataTransfer.setData("text/plain", r.id);
                      setDragId(r.id);
                    }}
                    onDragEnd={() => setDragId(null)}
                    onDragOver={(e) => {
                      e.preventDefault();
                      e.stopPropagation();
                    }}
                    onDrop={(e) => {
                      e.preventDefault();
                      e.stopPropagation();
                      if (e.dataTransfer.files?.length) {
                        addFiles(e.dataTransfer.files);
                        return;
                      }
                      reorderRefs(e.dataTransfer.getData("text/plain") || dragId, r.id);
                      setDragId(null);
                    }}
                  >
                    <img src={r.dataUrl} alt={`Реф ${idx + 1}`} draggable={false} />
                    <span className="reference-label">Реф {idx + 1}</span>
                    <button
                      type="button"
                      className="reference-remove"
                      title="Удалить референс"
                      onMouseDown={(e) => e.stopPropagation()}
                      onClick={() => setRefs(refs.filter((x) => x.id !== r.id))}
                    >
                      ×
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}
          {mode === "mosaic" && (
            <div className="mb-3" tabIndex={0}>
              <div className="btn-group mb-2 flex-wrap">
                {[
                  ["direct", "Transfer"],
                  ["combo", "Transfer Combo"],
                  ["synthetic", "Synthetic"],
                  ["synthetic_combo", "Synthetic Combo"],
                ].map(([id, label]) => (
                  <button
                    key={id}
                    type="button"
                    className={`btn btn-sm ${mosaicKind === id ? "btn-primary" : "btn-outline-primary"}`}
                    onClick={() => setMosaicKind(id)}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <p className="small text-muted">
                Текст стиля один. Рисует модель, выбранная выше, любая из твоих ключей.
                Ctrl+V или кнопка ниже вставляет фото в первый пустой слот.
                {mosaicKind.startsWith("synthetic") ? " Поза — отдельное фото тела." : ""}
              </p>
              <button type="button" className="btn btn-sm btn-outline-secondary mb-3" onClick={pasteMosaicClipboard}>
                Вставить из буфера
              </button>
              <div className="d-flex flex-wrap gap-3">
                {({
                  direct: ["Человек", "Комплект"],
                  combo: ["Человек", "Верх", "Низ"],
                  synthetic: ["Лицо", "Поза", "Одежда"],
                  synthetic_combo: ["Лицо", "Поза", "Верх", "Низ"],
                }[mosaicKind] || ["Человек", "Комплект"]).map((label, index) => (
                  <div key={label}>
                    <div className="form-label">{label}</div>
                    {mosaicRefs[index] ? (
                      <div className="reference-item">
                        <img src={mosaicRefs[index].dataUrl} alt={label} />
                        <span className="reference-label">{label}</span>
                        <button
                          type="button"
                          className="reference-remove"
                          onClick={() =>
                            setMosaicRefs((prev) => prev.map((item, i) => (i === index ? null : item)))
                          }
                        >
                          ×
                        </button>
                      </div>
                    ) : (
                      <input
                        className="form-control form-control-sm"
                        type="file"
                        accept="image/jpeg,image/png,image/webp"
                        onChange={async (e) => {
                          const extra = await collectImageFiles(e.target.files);
                          e.target.value = "";
                          if (!extra[0]) return;
                          setMosaicRefs((prev) => prev.map((item, i) => (i === index ? extra[0] : item)));
                        }}
                      />
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}
          {mode !== "mosaic" && (
            <PromptField
              id="generate-prompt"
              label="Описание"
              rows={3}
              value={prompt}
              onChange={setPrompt}
              length={promptLength}
              limit={MAX_PROMPT_LENGTH}
              required
            />
          )}
          {mode !== "mosaic" && (
          <>
          <div className="form-check mb-2">
            <input
              className="form-check-input"
              type="checkbox"
              checked={enhance}
              onChange={(e) => {
                setEnhance(e.target.checked);
                localStorage.setItem("nb_enhance", e.target.checked ? "1" : "0");
              }}
              id="enhance"
            />
            <label className="form-label form-check-label" htmlFor="enhance">
              GPT: автоулучшение промпта
            </label>
            <div className="form-text">
              Всегда до генерации: смягчит жёсткий NSFW (имя знаменитости оставит) и прогонит GPT — не только при бане.
            </div>
          </div>
          <div className="form-check mb-2">
            <input
              className="form-check-input"
              type="checkbox"
              checked={rewrite}
              onChange={(e) => {
                setRewrite(e.target.checked);
                localStorage.setItem("nb_rewrite", e.target.checked ? "1" : "0");
              }}
              id="rewrite"
            />
            <label className="form-label form-check-label" htmlFor="rewrite">
              GPT: автоулучшение при блокировках
            </label>
            <div className="form-text">
              Сразу смягчит жёсткий NSFW (имя оставит). При явном бане — ещё GPT lookalike и повтор.
            </div>
          </div>
          {user ? (
            <div className="mb-3">
              <button
                type="button"
                className="btn btn-outline-secondary btn-sm"
                onClick={() => setShowGptPrompts(true)}
              >
                Настроить промпты GPT…
              </button>
              <div className="form-text">Личные инструкции для улучшения / переписи — только ваш аккаунт.</div>
            </div>
          ) : null}
          </>
          )}
          {mode !== "mosaic" && parameters && (
            <div className="row g-2 mb-3">
              {parameters.resolutions.length > 0 && (
                <label className="col-6">Разрешение
                  <select className="form-select" value={settings.resolution} onChange={(e) => setResolution(e.target.value)}>
                    {parameters.resolutions.map((size) => <option key={size}>{size}</option>)}
                  </select>
                </label>
              )}
              <AspectPicker ratios={parameters.aspects} value={settings.aspect_ratio} onChange={setAspect} />
              {Object.entries(parameters.options).map(([name, values]) => (
                <label className="col-6" key={name}>{OPTION_LABELS[name]}
                  <select className="form-select" value={settings.image_options[name]}
                    onChange={(e) => setImageOptions({ ...imageOptions, [name]: e.target.value })}>
                    {values.map((value) => (
                      <option key={value} value={value}
                        disabled={value === "transparent" && !["png", "webp"].includes(settings.image_options.output_format)}>
                        {imageOptionLabel(name, value)}
                      </option>
                    ))}
                  </select>
                </label>
              ))}
              {parameters.compression_formats?.includes(settings.image_options.output_format) && (
                <label className="col-6">Сжатие, %
                  <input className="form-control" type="number" min="0" max="100" step="1" placeholder="Авто"
                    value={settings.image_options.output_compression ?? ""}
                    onChange={(e) => setImageOptions({ ...imageOptions, output_compression: e.target.value })} />
                </label>
              )}
            </div>
          )}
          <button id="sendToGenerate" className="btn btn-primary w-100" disabled={busy || (user && !parameters?.serving)}>
            {busy ? "Отправка…" : "Сгенерировать"}
          </button>
        </form>
      </div>
      {showGptPrompts ? <GptPromptsModal onClose={() => setShowGptPrompts(false)} /> : null}
    </div>
  );
});

export default GenerateForm;
