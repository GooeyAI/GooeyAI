import { useEffect, useRef, useState } from "react";
import type {
  CSSObjectWithLabel,
  MenuProps,
  MultiValueGenericProps,
  OptionProps,
  PlaceholderProps,
  SingleValueProps,
} from "react-select";
import Select, { components } from "react-select";
import { fetchServerAPI } from "~/fetchServerAPI";
import { InputLabel } from "~/gooeyInput";
import { useJsonFormInput } from "~/jsonFormInput";
import { ClientOnlySuspense } from "~/lazyImports";
import { RenderedMarkdown } from "~/renderedMarkdown";

export default function GooeySelect({
  props,
  onChange,
  state,
}: {
  props: Record<string, any>;
  onChange: () => void;
  state: Record<string, any>;
}) {
  let {
    defaultValue,
    name,
    label,
    styles,
    help,
    tooltipPlacement,
    options_url,
    ...args
  } = props;
  const lazy = useLazyOptions(options_url, args.options);
  if (lazy.options) {
    // the page only has the selected ones, some of which may not be in the fetched list
    const fetched = new Set(lazy.options.map((opt) => opt.value));
    args.options = [
      ...lazy.options,
      ...args.options.filter((opt: any) => !fetched.has(opt.value)),
    ];
  }
  let [JsonFormInput, value, setValue] = useJsonFormInput({
    defaultValue,
    name,
    state,
    args,
  });

  let onSelectChange = (newValue: any) => {
    if (newValue === undefined) return;
    if (!newValue) {
      setValue(newValue);
    } else if (args.isMulti) {
      setValue(newValue.map((opt: any) => opt.value));
    } else {
      setValue(newValue.value);
    }
    onChange();
  };

  let selectValue = args.options.filter((opt: any) =>
    args.isMulti ? value.includes(opt.value) : opt.value === value
  );
  // if selectedValue is not in options, then set it to the first option
  useEffect(() => {
    if (!selectValue.length && !args.allow_none && args.options.length) {
      setValue(args.isMulti ? [args.options[0].value] : args.options[0].value);
    }
  }, [args.isMulti, args.options, selectValue, setValue]);

  styles = {
    ...styles,
    menu: {
      width: "max-content",
      minWidth: "100%",
      maxWidth: "80vw",
      zIndex: 9999,
      ...styles?.menu,
    },
  };

  return (
    <div className={`gui-input gui-input-select ${args.className ?? ""}`}>
      <InputLabel
        label={label}
        help={help}
        tooltipPlacement={tooltipPlacement}
      />
      <JsonFormInput />
      <ClientOnlySuspense
        fallback={
          <select
            style={{ height: "38px", maxWidth: "90%", border: "none" }}
            className="d-flex align-items-center"
            disabled
          >
            {selectValue && (
              <option>
                <RenderedMarkdown
                  body={selectValue.map((it: any) => it.label).join(" | ")}
                  className="container-margin-reset"
                />
              </option>
            )}
            {args.options.map((opt: any) => (
              <option key={opt.value}>
                <RenderedMarkdown
                  body={opt.label}
                  className="container-margin-reset"
                />
              </option>
            ))}
          </select>
        }
      >
        {() => (
          <Select
            value={selectValue[0]?.value ? selectValue : null}
            onChange={onSelectChange}
            components={{
              Option,
              SingleValue,
              MultiValueLabel,
              Placeholder,
              Menu,
            }}
            // The menu is rendered on `body` rather than beside the control, because the
            // control is not always somewhere a menu can escape from: layout v2 puts its
            // forms inside a scrolling config pane nested in a pane with `overflow: hidden`,
            // and an inline menu is clipped by the first of those it grows past. A portal has
            // no clipping ancestor to hit. `menuPosition: fixed` goes with it - the portal is
            // placed against the viewport, so the menu must be measured the same way.
            menuPortalTarget={
              typeof document !== "undefined" ? document.body : undefined
            }
            menuPosition="fixed"
            // A portaled menu is positioned when it opens and does not follow a scroll
            // container moving underneath it, so it closes instead of floating away from its
            // control. Scrolling the menu's own list is exempt - that is not the page moving.
            closeMenuOnScroll={(e: Event) =>
              !(e.target instanceof Element) ||
              !e.target.closest("." + MENU_CLASS)
            }
            styles={{
              // above Bootstrap's modal (1055) - a select inside a dialog is common, and the
              // portal puts this at the end of `body` either way
              menuPortal: (base: CSSObjectWithLabel) => ({
                ...base,
                zIndex: 9999,
              }),
              // caller styles last, so a call site can still override the defaults above
              ...Object.fromEntries(
                Object.entries(styles ?? {}).map(([key, style]) => {
                  if (!style) return [key, undefined];
                  return [
                    key,
                    (base: CSSObjectWithLabel) => ({ ...base, ...style }),
                  ];
                })
              ),
            }}
            placeholder={selectValue[0]?.label}
            {...args}
            {...lazy.selectProps}
          />
        )}
      </ClientOnlySuspense>
    </div>
  );
}

type SelectOption = { value: string; label: string };

/** Options fetched from `url` whenever the menu opens, instead of being in the page. If the
 *  page has `selected` ones, also once it loads, for their labels. */
function useLazyOptions(
  url: string | null | undefined,
  selected: SelectOption[]
) {
  const [options, setOptions] = useState<SelectOption[] | null>(null);
  const [status, setStatus] = useState<"idle" | "loading" | "failed">("idle");

  const load = async () => {
    if (!url) return;
    setStatus("loading");
    try {
      setOptions(await fetchServerAPI<SelectOption[]>(url));
      setStatus("idle");
    } catch (err) {
      console.error(err);
      setStatus("failed");
    }
  };
  useEffect(() => {
    if (selected.length) load();
  }, [url]);

  if (!url) return { options: null, selectProps: {} };
  return {
    options,
    selectProps: {
      onMenuOpen: load,
      isLoading: status === "loading",
      noOptionsMessage: () =>
        status === "failed" ? "Couldn't load options" : "No options",
    },
  };
}

/* A stable hook on the menu. react-select's own class is an emotion hash (`css-xxxx-menu`),
   and matching that by substring also catches unrelated things like `account-menu-icon`. */
const MENU_CLASS = "gooey-select-menu";

const Menu = (props: MenuProps) => {
  const menuRef = useRef<HTMLDivElement | null>(null);

  /* Keep the menu inside the viewport. A call site can widen a menu past its control, so
   * neither edge is safe - clamped to the viewport and capped to its width. */
  useEffect(() => {
    const menu = menuRef.current;
    if (!menu || !props.selectProps.menuIsOpen) return;
    const margin = 8;
    // cleared first, so reopening measures the menu's natural position rather than the one
    // the previous pass nudged it to
    menu.style.left = "";
    menu.style.right = "";
    menu.style.maxWidth = `${window.innerWidth - margin * 2}px`;
    const rect = menu.getBoundingClientRect();
    let shift = 0;
    if (rect.right > window.innerWidth - margin) {
      shift = window.innerWidth - margin - rect.right;
    }
    if (rect.left + shift < margin) {
      shift = margin - rect.left;
    }
    if (shift) menu.style.left = `${shift}px`;
  }, [props.selectProps.menuIsOpen]);

  /* react-select measures the menu through its own `innerRef` to decide whether it fits
   * below the control or must flip above it, so that ref has to be fed too - replacing it
   * leaves the menu stuck below, running off the bottom of the screen. */
  const { innerRef } = props;
  const setMenuRef = (el: HTMLDivElement | null) => {
    menuRef.current = el;
    if (typeof innerRef === "function") {
      innerRef(el);
    } else if (innerRef) {
      (innerRef as React.MutableRefObject<HTMLDivElement | null>).current = el;
    }
  };

  return (
    <components.Menu {...props} innerRef={setMenuRef} className={MENU_CLASS}>
      {props.children}
    </components.Menu>
  );
};

const Option = (props: OptionProps) => (
  <components.Option
    {...props}
    children={
      <RenderedMarkdown body={props.label} className="container-margin-reset" />
    }
  />
);

const SingleValue = ({ children, ...props }: SingleValueProps) => (
  <components.SingleValue {...props}>
    {children ? (
      <RenderedMarkdown
        body={children.toString()}
        className="container-margin-reset"
      />
    ) : null}
  </components.SingleValue>
);

const MultiValueLabel = ({
  children,
  ...props
}: MultiValueGenericProps<any>) => (
  <components.MultiValueLabel {...props}>
    {children ? (
      <RenderedMarkdown
        body={children.toString()}
        className="container-margin-reset"
      />
    ) : null}
  </components.MultiValueLabel>
);

const Placeholder = (props: PlaceholderProps) => {
  if (props.children) {
    props = {
      ...props,
      children: (
        <RenderedMarkdown
          body={props.children.toString()}
          className="container-margin-reset"
        />
      ),
    };
  }
  return <components.Placeholder {...props} />;
};
