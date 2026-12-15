import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";
import { ASPECTS, GROUP_LABELS, PROVIDER_BADGE, fileToDataUrl, toast } from "../toast.js";
import GptPromptsModal from "./GptPromptsModal.jsx";

const GROUP_ORDER = ["bananalab", "replicate", "openrouter"];

const MAX_REF_COUNT = 4;
const MAX_REF_BYTES = 20 * 1024 * 1024;
const MAX_PROMPT_LENGTH = 8000;
const MAX_NEGATIVE_LENGTH = 2000;
const ALLOWED_REF_TYPES = new Set(["image/jpeg", "image/png", "image/webp", "image/bmp", "image/gif"]);

function modelHasKey(meta, keys) {
  const ready = typeof keys?.has_bananalab_key === "boolean";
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
  const [negative, setNegative] = useState("");
  const [rewrite, setRewrite] = useState(() => localStorage.getItem("nb_rewrite") === "1");
  const [enhance, setEnhance] = useState(() => localStorage.getItem("nb_enhance") === "1");
  const [showGptPrompts, setShowGptPrompts] = useState(false);
  const [resolution, setResolution] = useState("1K");
  const [aspect, setAspect] = useState("1:1");
  const [aspectOpen, setAspectOpen] = useState(false);
  const [modelOpen, setModelOpen] = useState(false);
  const [steps, setSteps] = useState(50);
  const [guidance, setGuidance] = useState(7.5);
  const [seed, setSeed] = useState("");
  const [refs, setRefs] = useState([]);
  const [dragId, setDragId] = useState(null);

  useEffect(() => {
    if (!localStorage.getItem("nb_model") && defaultModel) setModelName(defaultModel);
  }, [defaultModel]);

  useEffect(() => {
    if ((modelName === "nano-banana" || modelName === "nano-banana-2-lite") && resolution !== "1K") {
      setResolution("1K");
    }
  }, [modelName, resolution]);

  useEffect(() => {
    if (!models || Object.keys(models).length === 0) return;
    if (typeof keys.has_bananalab_key !== "boolean") return;
    if (models[modelName] && modelHasKey(models[modelName], keys)) return;
    const ids = Object.keys(models);
    const fallback =
      ids.find((id) => modelHasKey(models[id], keys)) ||
      (models[defaultModel] ? defaultModel : ids[0]);
    if (!fallback || fallback === modelName) return;
    setModelName(fallback);
    localStorage.setItem("nb_model", fallback);
  }, [models, modelName, defaultModel, keys]);

  useEffect(() => {
    if (!aspectOpen && !modelOpen) return undefined;
    const close = () => {
      setAspectOpen(false);
      setModelOpen(false);
    };
    window.addEventListener("click", close);
    return () => window.removeEventListener("click", close);
  }, [aspectOpen, modelOpen]);

  // Single capture listener — do not also put onPaste on drop zones (that doubled refs).
  useEffect(() => {
    const onPaste = (e) => {
      const files = imageFilesFromClipboardEvent(e);
      if (!files.length) return;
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
  }, []);

  useImperativeHandle(ref, () => ({
    applyGeneration(gen, { modelOverride } = {}) {
      // Prefer the user's original text — never paste the GPT rewrite into the form.
      setPrompt(gen.original_prompt || gen.prompt || "");
      setNegative(gen.negative_prompt || "");
      setResolution(gen.resolution || "1K");
      setAspect(gen.aspect_ratio || "1:1");
      setSteps(gen.num_inference_steps || 50);
      setGuidance(gen.guidance_scale || 7.5);
      setSeed(gen.seed == null ? "" : String(gen.seed));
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
        setMode(urls.length || gen.generation_mode === "image-to-image" ? "image-to-image" : "text-to-image");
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
  const profile = modelEntry.params_profile || "nano";
  const showStepsGuidance = !["nano", "imagen", "gpt_openrouter"].includes(profile);
  const needsRefs = mode === "image-to-image";
  const aspectMeta = ASPECTS.find(([v]) => v === aspect) || ASPECTS[0];
  const promptLength = Array.from(prompt.trim()).length;
  const negativeLength = Array.from(negative.trim()).length;

  const grouped = {};
  Object.entries(models).forEach(([id, m]) => {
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
        guidance_scale: Number(guidance),
        num_inference_steps: Number(steps),
        seed: seed === "" ? null : Number(seed),
        rewrite_prompt: false,
        enhance_prompt: false,
        reference_images: shots.map((item) => item.dataUrl),
      });
      return;
    }
    if (promptLength > MAX_PROMPT_LENGTH || negativeLength > MAX_NEGATIVE_LENGTH) {
      const field = promptLength > MAX_PROMPT_LENGTH ? "generate-prompt" : "generate-negative-prompt";
      e.currentTarget.elements.namedItem(field)?.focus();
      toast("Сократите промпт до лимита, указанного под полем", "error");
      return;
    }
    const useRefs = mode === "image-to-image";
    await onGenerate({
      prompt,
      negative_prompt: negative || null,
      generation_mode: mode,
      model_name: modelName,
      resolution,
      aspect_ratio: aspect,
      guidance_scale: Number(guidance),
      num_inference_steps: Number(steps),
      seed: seed === "" ? null : Number(seed),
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
              onClick={() => setMode("image-to-image")}
            >
              Image-to-Image
            </button>
            {canMosaic && (
              <button
                type="button"
                className={`btn ${mode === "mosaic" ? "btn-primary" : "btn-outline-primary"}`}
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
                  setAspectOpen(false);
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
          <PromptField
            id="generate-negative-prompt"
            label="Негативный промпт"
            rows={2}
            value={negative}
            onChange={setNegative}
            length={negativeLength}
            limit={MAX_NEGATIVE_LENGTH}
          />
          </>
          )}
          {mode !== "mosaic" && (
          <div className="row mb-3">
            <div className="col-6">
              <label className="form-label">Разрешение</label>
              <select className="form-select" value={resolution} onChange={(e) => setResolution(e.target.value)}>
                <option>1K</option>
                <option disabled={modelName === "nano-banana" || modelName === "nano-banana-2-lite"}>2K</option>
                <option disabled={modelName === "nano-banana" || modelName === "nano-banana-2-lite"}>4K</option>
              </select>
            </div>
            <div className="col-6">
              <label className="form-label">Соотношение</label>
              <div className="custom-dropdown">
                <div
                  className={`custom-dropdown-selected ${aspectOpen ? "active" : ""}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    setModelOpen(false);
                    setAspectOpen((v) => !v);
                  }}
                >
                  <span className="custom-dropdown-icon">
                    <img src={aspectMeta[2]} alt="" />
                  </span>
                  <span className="custom-dropdown-text">{aspectMeta[1]}</span>
                  <span className="custom-dropdown-arrow">▾</span>
                </div>
                <div className={`custom-dropdown-menu ${aspectOpen ? "show" : ""}`}>
                  {ASPECTS.map(([value, label, icon]) => (
                    <button
                      type="button"
                      key={value}
                      className={`custom-dropdown-item ${value === aspect ? "selected" : ""}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        setAspect(value);
                        setAspectOpen(false);
                      }}
                    >
                      <span className="custom-dropdown-item-icon">
                        <img src={icon} alt="" />
                      </span>
                      <span>{label}</span>
                    </button>
                  ))}
                </div>
              </div>
            </div>
          </div>
          )}
          {showStepsGuidance && mode !== "mosaic" && (
            <div className="row mb-3">
              <div className="col-6">
                <label className="form-label">Шаги</label>
                <input className="form-control" type="number" value={steps} onChange={(e) => setSteps(e.target.value)} />
              </div>
              <div className="col-6">
                <label className="form-label">Guidance</label>
                <input className="form-control" type="number" step="0.5" value={guidance} onChange={(e) => setGuidance(e.target.value)} />
              </div>
            </div>
          )}
          <div className="mb-3">
            <label className="form-label">Seed</label>
            <input className="form-control" type="number" value={seed} onChange={(e) => setSeed(e.target.value)} placeholder="пусто = случайный" />
          </div>
          <button id="sendToGenerate" className="btn btn-primary w-100" disabled={busy}>
            {busy ? "Отправка…" : "Сгенерировать"}
          </button>
        </form>
      </div>
      {showGptPrompts ? <GptPromptsModal onClose={() => setShowGptPrompts(false)} /> : null}
    </div>
  );
});

export default GenerateForm;
