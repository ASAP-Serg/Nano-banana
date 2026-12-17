import { useCallback, useEffect, useRef, useState } from "react";
import { api, clearLegacyToken } from "./api.js";
import { isSafeMediaUrl, toast } from "./toast.js";
import Navbar from "./components/Navbar.jsx";
import StatusBar from "./components/StatusBar.jsx";
import GenerateForm, { settingsForModel } from "./components/GenerateForm.jsx";
import Gallery from "./components/Gallery.jsx";
import AdminPanel from "./components/AdminPanel.jsx";
import AuthModals from "./components/AuthModals.jsx";
import AccountModal from "./components/AccountModal.jsx";
import KeysModal from "./components/KeysModal.jsx";
import Lightbox from "./components/Lightbox.jsx";
import ParamsModal from "./components/ParamsModal.jsx";
import TotpSetup from "./components/TotpSetup.jsx";

export default function App() {
  const [theme, setTheme] = useState(() => localStorage.getItem("nb_theme") || "dark");
  const [user, setUser] = useState(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [showLogin, setShowLogin] = useState(false);
  const [showRegister, setShowRegister] = useState(false);
  const [showKeys, setShowKeys] = useState(false);
  const [showAccount, setShowAccount] = useState(false);
  const [showAdmin, setShowAdmin] = useState(() => sessionStorage.getItem("nb_admin_open") === "1");
  const [showTotp, setShowTotp] = useState(false);
  const [showTotpComplete, setShowTotpComplete] = useState(false);
  const [showCompleteProfile, setShowCompleteProfile] = useState(false);
  const [showForgot, setShowForgot] = useState(false);
  const [showReset, setShowReset] = useState(false);
  const [resetToken, setResetToken] = useState("");
  const [profileDraft, setProfileDraft] = useState(null);
  const [googleEnabled, setGoogleEnabled] = useState(false);
  const [passwordRegister, setPasswordRegister] = useState(false);
  const [initialVerifyEmail, setInitialVerifyEmail] = useState("");
  const [initialVerifyCode, setInitialVerifyCode] = useState("");
  const [mailEnabled, setMailEnabled] = useState(false);
  const [trustedDeviceDays, setTrustedDeviceDays] = useState(30);
  const [status, setStatus] = useState(null);
  const [models, setModels] = useState({});
  const [defaultModel, setDefaultModel] = useState("nano-banana-pro");
  const [keys, setKeys] = useState({});
  const [gallery, setGallery] = useState([]);
  const [galleryMeta, setGalleryMeta] = useState(null);
  const [galleryBlocked, setGalleryBlocked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [lightbox, setLightbox] = useState(null);
  const [infoItem, setInfoItem] = useState(null);
  const generateRef = useRef(null);
  const galleryRef = useRef([]);
  galleryRef.current = gallery;

  useEffect(() => {
    clearLegacyToken();
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute("data-bs-theme", theme);
    localStorage.setItem("nb_theme", theme);
  }, [theme]);

  useEffect(() => {
    api
      .providers()
      .then((p) => {
        setGoogleEnabled(Boolean(p?.google));
        setPasswordRegister(Boolean(p?.password_register));
        setMailEnabled(Boolean(p?.mail));
        if (p?.trusted_device_days) setTrustedDeviceDays(Number(p.trusted_device_days) || 30);
      })
      .catch(() => {
        setGoogleEnabled(false);
        setPasswordRegister(false);
        setMailEnabled(false);
      });
  }, []);

  const loadMe = useCallback(async () => {
    try {
      setUser(await api.me());
    } catch {
      setUser(null);
    } finally {
      setAuthChecked(true);
    }
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const auth = params.get("auth");
    if (!auth) return;
    const clean = () => {
      const url = new URL(window.location.href);
      url.searchParams.delete("auth");
      url.searchParams.delete("reason");
      window.history.replaceState({}, "", url.pathname + url.search + url.hash);
    };
    const cleanAll = () => {
      const url = new URL(window.location.href);
      url.searchParams.delete("auth");
      url.searchParams.delete("reason");
      url.searchParams.delete("token");
      window.history.replaceState({}, "", url.pathname + url.search + url.hash);
    };
    if (auth === "ok" || auth === "verified") {
      cleanAll();
      loadMe().then(() => toast(auth === "verified" ? "Email подтверждён" : "Вход выполнен"));
    } else if (auth === "totp_required") {
      cleanAll();
      setShowTotpComplete(true);
    } else if (auth === "complete_profile") {
      cleanAll();
      api
        .profilePending()
        .then((draft) => {
          setProfileDraft(draft);
          setShowCompleteProfile(true);
        })
        .catch(() => toast("Сессия регистрации истекла — войдите снова", "error"));
    } else if (auth === "reset") {
      // Prefer hash token (not in Referer / access logs); fall back to legacy query once.
      const hashParams = new URLSearchParams((window.location.hash || "").replace(/^#/, ""));
      const token = hashParams.get("token") || params.get("token") || "";
      const url = new URL(window.location.href);
      url.searchParams.delete("auth");
      url.searchParams.delete("reason");
      url.searchParams.delete("token");
      url.hash = "";
      window.history.replaceState({}, "", url.pathname + url.search);
      setResetToken(token);
      setShowReset(true);
    } else if (auth === "verify") {
      const hashParams = new URLSearchParams((window.location.hash || "").replace(/^#/, ""));
      const token = hashParams.get("token") || params.get("token") || "";
      const email = hashParams.get("email") || "";
      const code = (hashParams.get("code") || "").replace(/\D/g, "").slice(0, 8);
      const url = new URL(window.location.href);
      url.searchParams.delete("auth");
      url.searchParams.delete("reason");
      url.searchParams.delete("token");
      url.hash = "";
      window.history.replaceState({}, "", url.pathname + url.search);
      if (email && code) {
        api
          .verifyEmailCode(email, code)
          .then(() => loadMe().then(() => toast("Email подтверждён")))
          .catch(() => {
            setInitialVerifyEmail(email);
            setInitialVerifyCode(code);
            setShowRegister(true);
            toast("Введите код из письма", "error");
          });
        return;
      }
      if (email) {
        setInitialVerifyEmail(email);
        setInitialVerifyCode(code);
        setShowRegister(true);
        return;
      }
      if (!token) {
        toast("Ссылка подтверждения недействительна", "error");
        return;
      }
      api
        .verifyEmail(token)
        .then(() => loadMe().then(() => toast("Email подтверждён")))
        .catch((err) => toast(err.message || "Не удалось подтвердить email", "error"));
    } else if (auth === "error") {
      const reason = params.get("reason") || "";
      cleanAll();
      const messages = {
        google_denied: "Вход через Google отменён",
        state: "Ошибка безопасности входа — попробуйте снова",
        token: "Не удалось подтвердить аккаунт Google",
        conflict: "Этот email уже занят",
        disabled: "Аккаунт отключён",
        google_disabled: "Вход через Google не настроен",
        verify_token: "Ссылка подтверждения недействительна или устарела",
      };
      toast(messages[reason] || "Ошибка входа", "error");
    } else {
      clean();
    }
  }, [loadMe]);

  const handleAuthLost = useCallback(() => {
    setUser(null);
    setGallery([]);
    setGalleryMeta(null);
    setStatus(null);
    clearLegacyToken();
  }, []);

  const loadStatus = useCallback(async () => {
    try {
      setStatus(await api.serviceStatus(true));
    } catch (err) {
      if (err.status === 401) {
        handleAuthLost();
        return;
      }
      setStatus({
        state: "unknown",
        message: err.message || "Не удалось получить статус сервисов",
        services: [],
      });
    }
  }, [handleAuthLost]);

  const loadGallery = useCallback(async () => {
    if (!user) {
      setGallery([]);
      setGalleryBlocked(false);
      return;
    }
    if (galleryBlocked) return;
    try {
      const data = await api.list(50, 0);
      setGallery(data.generations || []);
      setGalleryMeta(data.meta || null);
      setGalleryBlocked(false);
    } catch (err) {
      if (err.status === 401) {
        handleAuthLost();
        return;
      }
      if (err.status === 403) {
        // Waiting for email/admin approve — stop polling, don't toast-spam.
        setGalleryBlocked(true);
        setGallery([]);
        setGalleryMeta(null);
        return;
      }
      toast(err.message, "error");
    }
  }, [user, galleryBlocked, handleAuthLost]);

  const loadModels = useCallback(async () => {
    if (!user) return;
    try {
      const data = await api.models();
      setModels(data.models || {});
      setDefaultModel(data.default_model || "nano-banana-pro");
    } catch (err) {
      if (err.status !== 403) toast(err.message, "error");
    }
    try {
      setKeys(await api.getKeys());
    } catch (err) {
      if (err.status === 403) setKeys({});
      else if (err.status !== 401) toast(err.message, "error");
    }
  }, [user]);

  useEffect(() => {
    loadMe();
  }, [loadMe]);

  useEffect(() => {
    if (user?.is_admin && user.totp_enabled === false) {
      setShowTotp(true);
    }
  }, [user]);

  useEffect(() => {
    if (!authChecked) return;
    if (!user) {
      setStatus(null);
      return;
    }
    loadStatus();
    const t = setInterval(loadStatus, 30000);
    return () => clearInterval(t);
  }, [authChecked, user, loadStatus]);

  // After admin approve / email verify, /me updates flags — resume gallery poll.
  useEffect(() => {
    setGalleryBlocked(false);
  }, [user?.id, user?.is_approved, user?.email_verified]);

  useEffect(() => {
    if (!user || galleryBlocked) return undefined;
    loadModels();
    let cancelled = false;
    let timer = null;
    const tick = async () => {
      await loadGallery();
      if (cancelled || galleryBlocked) return;
      const active = (galleryRef.current || []).some((g) =>
        ["pending", "running", "paused"].includes(g.status)
      );
      // Active jobs: 4s. Idle gallery: 30s. Blocked (403): effect tears down.
      timer = setTimeout(tick, active ? 4000 : 30000);
    };
    tick();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [user, galleryBlocked, loadModels, loadGallery]);

  async function onLogin(form, rememberDevice) {
    const emailOrUser = String(form.get("username") || "").trim();
    try {
      await api.login(emailOrUser, form.get("password"), form.get("totp"), rememberDevice);
      clearLegacyToken();
      setShowLogin(false);
      await loadMe();
      toast("Вход выполнен");
    } catch (err) {
      const msg = err.message || "";
      if (err.status === 403 && /не подтвержд/i.test(msg) && emailOrUser.includes("@")) {
        try {
          await api.resendVerification(emailOrUser);
          toast("Email не подтверждён — отправили письмо ещё раз", "error");
          return;
        } catch {
          /* fall through */
        }
      }
      toast(msg, "error");
    }
  }

  async function onTotpComplete(code, rememberDevice) {
    try {
      await api.totpComplete(code, rememberDevice);
      clearLegacyToken();
      setShowTotpComplete(false);
      await loadMe();
      toast("Вход выполнен");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function onRegister(e) {
    e.preventDefault();
    const form = new FormData(e.target);
    try {
      const result = await api.register(form.get("username"), form.get("email"), form.get("password"));
      clearLegacyToken();
      if (result?.needs_verification) {
        toast(result.message || "Проверьте почту — подтвердите email");
        return result;
      }
      setShowRegister(false);
      await loadMe();
      toast("Регистрация успешна");
      return result;
    } catch (err) {
      toast(err.message, "error");
      return null;
    }
  }

  async function onResendVerify(email) {
    const result = await api.resendVerification(email);
    toast(result?.message || "Если аккаунт есть — письмо отправлено");
    return result;
  }

  async function onVerifyCode(email, code) {
    await api.verifyEmailCode(email, code);
    clearLegacyToken();
    setShowRegister(false);
    setInitialVerifyEmail("");
    setInitialVerifyCode("");
    await loadMe();
    toast("Email подтверждён");
  }

  async function onForgot(email) {
    try {
      const result = await api.forgotPassword(email);
      setShowForgot(false);
      toast(result?.message || "Если аккаунт есть — письмо отправлено");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function onReset(token, password) {
    try {
      await api.resetPassword(token, password);
      clearLegacyToken();
      setShowReset(false);
      setResetToken("");
      await loadMe();
      toast("Пароль обновлён");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function onCompleteProfile(username) {
    try {
      const result = await api.completeProfile(username);
      clearLegacyToken();
      setShowCompleteProfile(false);
      setProfileDraft(null);
      if (result?.token_type === "pending_2fa") {
        setShowTotpComplete(true);
        return;
      }
      await loadMe();
      toast("Аккаунт готов");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function onLogout() {
    try {
      await api.logout();
    } catch {
      /* ignore */
    }
    clearLegacyToken();
    setUser(null);
    setGallery([]);
    setShowAdmin(false);
    setShowTotp(false);
    setNeedTotp(false);
  }

  async function onGenerate(payload) {
    setBusy(true);
    try {
      await api.generate(payload);
      toast("Генерация добавлена в очередь");
      await loadGallery();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function applyFromId(id, opts) {
    try {
      const gen = await api.generation(id);
      const hint = opts?.hint;
      generateRef.current?.applyGeneration(
        {
          ...gen,
          mosaic: gen?.mosaic || hint?.mosaic || gen?.generation_mode === "mosaic" || hint?.generation_mode === "mosaic",
          mosaic_kind: gen?.mosaic_kind || hint?.mosaic_kind,
          generation_mode:
            gen?.generation_mode === "mosaic" || hint?.generation_mode === "mosaic" || hint?.mosaic
              ? "mosaic"
              : gen?.generation_mode,
        },
        opts
      );
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function applyAdmin(id) {
    try {
      const gen = await api.adminGeneration(id);
      const mosaic = gen.generation_mode === "mosaic" || gen.mosaic || gen.mosaic_kind;
      const refs = Array.isArray(gen.reference_images) ? gen.reference_images.filter(Boolean).slice(0, 4) : [];
      generateRef.current?.applyGeneration({
        ...gen,
        // Only original refs — never shove the result image into the form.
        reference_images: refs,
        generation_mode: mosaic
          ? "mosaic"
          : refs.length
            ? "image-to-image"
            : gen.generation_mode || "text-to-image",
      });
      document.getElementById("generate-form")?.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function retryItem(item) {
    if (!item.fallback_model) {
      toast("Fallback-модель не задана", "error");
      return;
    }
    try {
      const gen = await api.generation(item.id);
      await onGenerate({
        prompt: gen.original_prompt || gen.prompt || "",
        negative_prompt: gen.negative_prompt || null,
        generation_mode: gen.generation_mode || "text-to-image",
        model_name: item.fallback_model,
        ...settingsForModel(models[item.fallback_model]?.parameters, gen.resolution, gen.aspect_ratio, gen.image_options),
        guidance_scale: Number.isFinite(Number(gen.guidance_scale)) ? Number(gen.guidance_scale) : 7.5,
        num_inference_steps: Number.isFinite(Number(gen.num_inference_steps)) ? Number(gen.num_inference_steps) : 50,
        seed: gen.seed ?? null,
        rewrite_prompt: Boolean(gen.rewrite_requested),
        enhance_prompt: Boolean(gen.enhance_requested),
        reference_images: Array.isArray(gen.reference_images) ? gen.reference_images : [],
      });
    } catch (err) {
      toast(err.message, "error");
    }
  }

  const lightboxItems = gallery.filter((g) => isSafeMediaUrl(g.result_url));

  return (
    <>
      <Navbar
        theme={theme}
        onToggleTheme={() => setTheme(theme === "dark" ? "light" : "dark")}
        user={user}
        onLogin={() => setShowLogin(true)}
        onKeys={() => setShowKeys(true)}
        onAccount={() => setShowAccount(true)}
        onAdmin={() => {
          if (user?.is_admin && !user.totp_enabled) setShowTotp(true);
          else {
            sessionStorage.setItem("nb_admin_open", "1");
            setShowAdmin(true);
          }
        }}
        onTotp={() => setShowTotp(true)}
        onLogout={onLogout}
      />
      <StatusBar status={status} />
      {user && !user.is_admin && (
        <>
          {!user.email_verified && !user.google_linked && (
            <div className="container-fluid mt-3">
              <div className="alert alert-warning mb-0 d-flex flex-wrap align-items-center gap-2">
                <span>Подтвердите email — без этого генерации недоступны.</span>
                <button
                  type="button"
                  className="btn btn-sm btn-outline-dark"
                  onClick={() => setShowAccount(true)}
                >
                  Указать / подтвердить почту
                </button>
                <button
                  type="button"
                  className="btn btn-sm btn-link"
                  onClick={async () => {
                    try {
                      await api.resendVerification(user.email);
                      toast("Если аккаунт не подтверждён — письмо отправлено");
                    } catch (err) {
                      toast(err.message, "error");
                    }
                  }}
                >
                  Отправить письмо снова
                </button>
              </div>
            </div>
          )}
          {user.is_approved === false && (
            <div className="container-fluid mt-3">
              <div className="alert alert-info mb-0">
                Email подтверждён. Аккаунт на проверке у администратора — генерации откроют после апрува.
              </div>
            </div>
          )}
        </>
      )}
      <main className="container-fluid my-4">
        <div className="nb-workspace">
          <div className="nb-workspace-form">
            <GenerateForm
              ref={generateRef}
              user={user}
              models={models}
              defaultModel={defaultModel}
              keys={keys}
              busy={busy}
              onGenerate={onGenerate}
              onNeedLogin={() => setShowLogin(true)}
              onNeedKeys={() => setShowKeys(true)}
            />
          </div>
          <div className="nb-workspace-gallery">
            <Gallery
              user={user}
              gallery={gallery}
              galleryMeta={galleryMeta}
              onRefresh={loadGallery}
              onDelete={async (id) => {
                await api.deleteGeneration(id);
                await loadGallery();
              }}
              onOpen={(idx) => {
                const item = gallery[idx];
                const li = lightboxItems.findIndex((g) => g.id === item.id);
                if (li >= 0) setLightbox(li);
              }}
              onInfo={setInfoItem}
              onReuse={(item) => applyFromId(item.id, { hint: item })}
              onRetry={retryItem}
            />
          </div>
        </div>
        {showAdmin && user?.is_admin && user?.totp_enabled && (
          <AdminPanel
            currentUser={user}
            onClose={() => {
              sessionStorage.removeItem("nb_admin_open");
              setShowAdmin(false);
            }}
            onInsertToForm={applyAdmin}
          />
        )}
      </main>
      <AuthModals
        showLogin={showLogin}
        showRegister={showRegister}
        showTotpComplete={showTotpComplete}
        showCompleteProfile={showCompleteProfile}
        showForgot={showForgot}
        showReset={showReset}
        resetToken={resetToken}
        profileDraft={profileDraft}
        onCloseLogin={() => setShowLogin(false)}
        onCloseRegister={() => setShowRegister(false)}
        onCloseTotpComplete={() => setShowTotpComplete(false)}
        onCloseCompleteProfile={() => {
          setShowCompleteProfile(false);
          setProfileDraft(null);
        }}
        onCloseForgot={() => setShowForgot(false)}
        onCloseReset={() => {
          setShowReset(false);
          setResetToken("");
        }}
        onOpenRegister={() => {
          setShowLogin(false);
          setShowForgot(false);
          setShowRegister(true);
        }}
        onOpenLogin={() => {
          setShowRegister(false);
          setShowForgot(false);
          setShowLogin(true);
        }}
        onOpenForgot={() => {
          setShowLogin(false);
          setShowForgot(true);
        }}
        onLogin={onLogin}
        onRegister={onRegister}
        onResendVerify={onResendVerify}
        onVerifyCode={onVerifyCode}
        onTotpComplete={onTotpComplete}
        onForgot={onForgot}
        onReset={onReset}
        onCompleteProfile={onCompleteProfile}
        googleEnabled={googleEnabled}
        passwordRegister={passwordRegister}
        mailEnabled={mailEnabled}
        trustedDeviceDays={trustedDeviceDays}
        initialVerifyEmail={initialVerifyEmail}
        initialVerifyCode={initialVerifyCode}
      />
      {showTotp && user?.is_admin && !user.totp_enabled && (
        <TotpSetup
          onClose={() => setShowTotp(false)}
          onEnabled={async () => {
            setShowTotp(false);
            await loadMe();
          }}
        />
      )}
      {showAccount && user && (
        <AccountModal
          user={user}
          onClose={() => setShowAccount(false)}
          onUsernameChanged={(next) => setUser(next)}
          onUserUpdated={(next) => setUser(next)}
          onDeleted={() => {
            clearLegacyToken();
            setUser(null);
            setGallery([]);
            setShowAccount(false);
          }}
        />
      )}
      {showKeys && (
        <KeysModal
          keys={keys}
          onClose={() => setShowKeys(false)}
          onSaved={(next) => {
            setKeys(next);
            loadModels();
          }}
        />
      )}
      {lightbox != null && (
        <Lightbox items={lightboxItems} index={lightbox} onClose={() => setLightbox(null)} onIndex={setLightbox} />
      )}
      {infoItem && <ParamsModal item={infoItem} onClose={() => setInfoItem(null)} />}
      <div id="nb-toast" style={{ display: "none", zIndex: 1080 }} />
    </>
  );
}
