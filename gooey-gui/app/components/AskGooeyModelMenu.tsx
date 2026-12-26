import Tippy from "@tippyjs/react";
import { useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import type { AIModelOption } from "@gooey-types/ask_gooey_new_props";

// on a phone the 320px menu would hang off the right edge; keep 16px clear of it
const POPPER_OPTIONS = {
  strategy: "fixed" as const,
  modifiers: [{ name: "preventOverflow", options: { padding: 16 } }],
};

/** The composer's model trigger and its menu (Figma "Model + effort menu"). */
export function AskGooeyModelMenu({
  options,
  selected,
  onSelect,
  disabled,
}: {
  options: AIModelOption[];
  selected: string | null;
  onSelect: (id: string) => void;
  disabled: boolean;
}) {
  const [open, setOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const current = options.find((o) => o.id === selected) ?? options[0];
  if (!current) return null;

  const close = () => {
    setOpen(false);
    triggerRef.current?.focus();
  };
  const pick = (id: string) => {
    onSelect(id);
    close();
  };
  const onListKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === "Escape") {
      e.preventDefault();
      close();
      return;
    }
    if (e.key === "Tab") {
      // the menu sits at the end of <body>; Tab from the trigger stays in the composer
      close();
      return;
    }
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const items = optionButtons(listRef.current);
    const at = items.indexOf(document.activeElement as HTMLButtonElement);
    const step = e.key === "ArrowDown" ? 1 : -1;
    items[(at + step + items.length) % items.length]?.focus();
  };

  const menu = (
    <div
      ref={listRef}
      role="listbox"
      aria-label="Model"
      className="ask-gooey-model-menu"
      onKeyDown={onListKeyDown}
    >
      {options.map((option) => (
        <button
          key={option.id}
          type="button"
          role="option"
          aria-selected={option.id === current.id}
          onClick={() => pick(option.id)}
          className="ask-gooey-model-option"
        >
          {option.photo_url ? (
            <img
              src={option.photo_url}
              alt=""
              className="ask-gooey-model-logo"
            />
          ) : (
            <span className="ask-gooey-model-logo" />
          )}
          <span className="ask-gooey-model-text">
            <span className="ask-gooey-model-title">{option.title}</span>
            {option.description && (
              <span className="ask-gooey-model-description">
                {option.description}
              </span>
            )}
          </span>
          {option.id === current.id && (
            <i className="fa-regular fa-check ask-gooey-model-check" />
          )}
        </button>
      ))}
    </div>
  );

  return (
    <Tippy
      visible={open}
      onClickOutside={() => setOpen(false)}
      onMount={() => selectedButton(listRef.current)?.focus()}
      interactive
      theme="ask-gooey-model-menu"
      animation={false}
      placement="top-start"
      appendTo={() => document.body}
      zIndex={11000}
      arrow={false}
      offset={[0, 8]}
      maxWidth="none"
      popperOptions={POPPER_OPTIONS}
      content={menu}
    >
      <button
        ref={triggerRef}
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={`Model: ${current.title}`}
        disabled={disabled}
        onClick={() => setOpen((isOpen) => !isOpen)}
        className="ask-gooey-model-trigger"
      >
        {current.title}
      </button>
    </Tippy>
  );
}

function optionButtons(list: HTMLElement | null) {
  return Array.from(
    list?.querySelectorAll<HTMLButtonElement>('[role="option"]') ?? []
  );
}

function selectedButton(list: HTMLElement | null) {
  return list?.querySelector<HTMLButtonElement>('[aria-selected="true"]');
}
