import { useEffect, useId, useRef, useState } from "react";
import { ASPECTS } from "../toast.js";

const icons = new Map(ASPECTS.map(([ratio, , src]) => [ratio, src]));

function AspectIcon({ ratio }) {
  if (icons.has(ratio)) return <img src={icons.get(ratio)} alt="" />;
  const auto = ratio === "auto";
  const [w, h] = auto ? [1, 1] : ratio.split(":").map(Number);
  const width = 24 * w / Math.max(w, h);
  const height = 24 * h / Math.max(w, h);
  return (
    <svg width="26" height="26" viewBox="0 0 28 28" aria-hidden="true">
      <rect x={(28 - width) / 2} y={(28 - height) / 2} width={width} height={height}
        fill="none" stroke="#667eea" strokeWidth="1.5" strokeDasharray={auto ? "3 2" : undefined} />
    </svg>
  );
}

export default function AspectPicker({ ratios, value, onChange }) {
  const id = useId();
  const trigger = useRef(null);
  const menu = useRef(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (open) menu.current?.querySelector('[aria-selected="true"]')?.focus({ preventScroll: true });
  }, [open]);

  function close() {
    setOpen(false);
    trigger.current?.focus({ preventScroll: true });
  }

  function navigate(event) {
    const keys = ["ArrowDown", "ArrowUp", "Home", "End", "Escape"];
    if (!keys.includes(event.key)) return;
    event.preventDefault();
    if (event.key === "Escape") return close();
    if (!open) return setOpen(true);
    const buttons = Array.from(menu.current.querySelectorAll("button"));
    const current = buttons.indexOf(document.activeElement);
    const positions = { Home: 0, End: buttons.length - 1, ArrowDown: current + 1, ArrowUp: current - 1 };
    buttons[(positions[event.key] + buttons.length) % buttons.length]?.focus();
  }

  return (
    <div className="col-6">
      <label id={id + "-label"} htmlFor={id}>Соотношение</label>
      <div className="custom-dropdown" onKeyDown={navigate}
        onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false); }}>
        <button id={id} type="button" ref={trigger}
          className={"custom-dropdown-selected w-100" + (open ? " active" : "")}
          aria-labelledby={id + "-label " + id + "-value"} aria-haspopup="listbox" aria-expanded={open}
          onClick={() => setOpen(!open)}>
          <span className="custom-dropdown-icon"><AspectIcon ratio={value} /></span>
          <span className="custom-dropdown-text text-start" id={id + "-value"}>{value === "auto" ? "Авто" : value}</span>
          <span className="custom-dropdown-arrow" aria-hidden="true">▾</span>
        </button>
        {open && (
          <div className="custom-dropdown-menu show" role="listbox" ref={menu} aria-labelledby={id + "-label"}>
            {ratios.map((ratio) => (
              <button type="button" key={ratio} role="option" aria-selected={value === ratio} tabIndex={-1}
                className={"custom-dropdown-item" + (value === ratio ? " selected" : "")}
                onClick={() => { onChange(ratio); close(); }}>
                <span className="custom-dropdown-item-icon"><AspectIcon ratio={ratio} /></span>
                {ratio === "auto" ? "Авто" : ratio}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
