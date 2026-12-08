import "./RecipeWorkspace.css";

import clsx from "clsx";
import type { ReactNode } from "react";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
} from "react";

import type { EditorRunBarProps } from "@gooey-types/recipe_top_bar_props";
import type {
  PageShellConfig,
  RecipeSurfaceProps,
  RecipeWorkspacePanesProps,
  RecipeWorkspaceProps,
  RecipeWorkspaceTriggerProps,
} from "@gooey-types/recipe_workspace_props";
import { useWorkspaceLayout } from "~/appShellContext";
import type { CustomComponentProps } from "~/components";
import type { TreeNode } from "~/renderer";
import { RenderedChildren } from "~/renderer";

import { EcoCostButton } from "../EcoModal";
import { encodeSubmitIntent } from "../RecipeTopBar/submitIntent";
import { LocalWorkspacePaneControl } from "../WorkspacePaneControl";
import {
  collapsePane,
  paneRolesForLayout,
  revealRunOutput,
  workspaceControlsForLayout,
} from "./paneState";
import { namedSurfaceSlots } from "./surfaceSlots";

type RecipeWorkspaceContextValue = {
  config: PageShellConfig;
  activeEditorPane: string | null;
  setActiveEditorPane: (paneId: string) => void;
};
const RecipeWorkspaceContext =
  createContext<RecipeWorkspaceContextValue | null>(null);

export function RecipeWorkspace({
  children,
  onChange,
  state,
  config,
}: CustomComponentProps & RecipeWorkspaceProps) {
  const { layout, storedLayout, hydrated, selectLayout } =
    useWorkspaceLayout(config);
  const surfaces = namedSurfaceSlots(children);
  const roles = paneRolesForLayout(layout);
  const controls = workspaceControlsForLayout(layout, config.views);
  // opening a second pane goes to the run layout; a page whose run layout is one pane has
  // nothing to open
  if (config.run_layout.kind !== "split") {
    controls.addEditor = controls.addPreview = false;
  }

  return (
    <RecipeWorkspaceProvider key={config.storage_key} config={config}>
      <div
        className={clsx(
          "recipe-workspace py-lg-2",
          !hydrated && "gooey-until-hydrated"
        )}
      >
        <WorkspacePane
          className="recipe-workspace-about"
          role={roles.about}
          node={surfaces.about}
          onChange={onChange}
          state={state}
        />
        <WorkspacePane
          className="recipe-workspace-editor"
          role={roles.editor}
          node={surfaces.editor}
          onChange={onChange}
          state={state}
          rightControls={
            <>
              {controls.closePreview && (
                <LocalWorkspacePaneControl
                  label="Close Preview"
                  icon={{
                    kind: "font_awesome",
                    class_name: "fa-regular fa-table-columns-merge-next",
                  }}
                  onClick={() =>
                    selectLayout(collapsePane(storedLayout, "preview"))
                  }
                />
              )}
              {controls.addPreview && (
                <LocalWorkspacePaneControl
                  label="Open Preview"
                  icon={{
                    kind: "font_awesome",
                    class_name: "fa-regular fa-table-columns-add-after",
                  }}
                  className="d-none d-lg-inline-flex"
                  onClick={() => selectLayout(config.run_layout)}
                />
              )}
            </>
          }
        />
        <WorkspacePane
          className="recipe-workspace-preview"
          role={roles.preview}
          node={surfaces.preview}
          onChange={onChange}
          state={state}
          leftControls={
            controls.addEditor && (
              <LocalWorkspacePaneControl
                label="Open Edit"
                icon={{
                  kind: "font_awesome",
                  class_name: "fa-regular fa-table-columns-add-before",
                }}
                className="d-none d-lg-inline-flex"
                onClick={() => selectLayout(config.run_layout)}
              />
            )
          }
        />
      </div>
    </RecipeWorkspaceProvider>
  );
}

function RecipeWorkspaceProvider({
  children,
  config,
}: {
  children: ReactNode;
  config: PageShellConfig;
}) {
  const [activeEditorPane, setActiveEditorPane] = useState<string | null>(null);
  return (
    <RecipeWorkspaceContext.Provider
      value={{ config, activeEditorPane, setActiveEditorPane }}
    >
      {children}
    </RecipeWorkspaceContext.Provider>
  );
}

export function RecipeWorkspacePanes({
  children,
  onChange,
  state,
  panes,
}: CustomComponentProps & RecipeWorkspacePanesProps) {
  const { activeEditorPane, setActiveEditorPane } = useRecipeWorkspaceContext();
  const selectedPaneId = panes.some((pane) => pane.id === activeEditorPane)
    ? activeEditorPane
    : panes[0]?.id;

  // A deferred pane's body arrives on a second pass: writing its key into the form state and
  // posting silently is what asks for it, and the skeleton below stands in until it lands.
  useEffect(() => {
    for (let pane of panes) {
      if (!pane.load_key) continue;
      let isSelected = pane.id == selectedPaneId;
      if (state[pane.load_key] === isSelected) continue;
      state[pane.load_key] = isSelected;
      onChange({ target: null, silent: true });
    }
  }, [panes, selectedPaneId, state, onChange]);

  if (panes.length !== children.length) {
    throw new Error("RecipeWorkspacePanes requires one child per pane");
  }
  return (
    <div className="d-flex flex-column h-100" style={{ minHeight: 0 }}>
      {/* The editor's place in the page outline: the pills are buttons, so the section and
          each pane get visually hidden headings. Out of flow, so the flex column is unchanged. */}
      <h2 className="visually-hidden">How it works</h2>
      <div className="recipe-workspace-pane-tabs mb-1" role="tablist">
        {panes.map((pane) => {
          const selected = pane.id === selectedPaneId;
          return (
            <button
              key={pane.id}
              id={`editor-pane-tab-${pane.id}`}
              type="button"
              role="tab"
              className={selected ? "pane-active" : undefined}
              aria-selected={selected}
              aria-controls={`editor-pane-${pane.id}`}
              onClick={() => setActiveEditorPane(pane.id)}
            >
              {pane.label}
              {/* The space is for the tab's accessible name ("Knowledge 4", not
                  "Knowledge4"); the flex button drops it from layout, the margin spaces it. */}
              {pane.count ? (
                <>
                  {" "}
                  <span className="recipe-workspace-pane-count">
                    {pane.count}
                  </span>
                </>
              ) : null}
            </button>
          );
        })}
      </div>
      <div
        // Both: `scrollbar-gutter` keeps the pane's two margins equal, the thin scrollbar
        // is theirs. Still no `pe-*` - that sat on top of the editor's own inset.
        className="recipe-workspace-pane-scroll gooey-thin-scroll flex-grow-1 pt-2"
        style={{ minHeight: 0 }}
      >
        {panes.map((pane, index) => (
          <div
            key={pane.id}
            id={`editor-pane-${pane.id}`}
            className="recipe-workspace-pane-panel"
            role="tabpanel"
            aria-labelledby={`editor-pane-tab-${pane.id}`}
            hidden={pane.id !== selectedPaneId}
            aria-busy={pane.load_key ? true : undefined}
          >
            <h3 className="visually-hidden">{pane.heading ?? pane.label}</h3>
            {children[index].children.length < 1 ? (
              <DeferredPaneSkeleton />
            ) : (
              <RenderedChildren
                children={[children[index]]}
                onChange={onChange}
                state={state}
              />
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

/* Shaped rather than a spinner: the pane would otherwise collapse to nothing and jolt when
   the body lands. Two blocks, standing in for the run metadata strip and the steps below it. */
function DeferredPaneSkeleton() {
  return (
    <div className="recipe-workspace-pane-skeleton" aria-hidden="true">
      <div className="recipe-workspace-pane-skeleton-strip" />
      <div className="recipe-workspace-pane-skeleton-block" />
    </div>
  );
}

export function RecipeWorkspaceTrigger({
  children,
  onChange,
  state,
  layout,
  editor_pane,
  className,
}: CustomComponentProps & RecipeWorkspaceTriggerProps) {
  const { config, setActiveEditorPane } = useRecipeWorkspaceContext();
  const { selectLayout } = useWorkspaceLayout(config);
  const handleClick = () => {
    selectLayout(layout);
    if (editor_pane) {
      setActiveEditorPane(editor_pane);
    }
  };
  return (
    <button
      type="button"
      className={className ?? undefined}
      onClick={handleClick}
    >
      <RenderedChildren children={children} onChange={onChange} state={state} />
    </button>
  );
}

export function RecipeSurface({
  children,
  onChange,
  state,
}: CustomComponentProps & RecipeSurfaceProps) {
  return (
    <RenderedChildren children={children} onChange={onChange} state={state} />
  );
}

/** Run, and the estimate, at the foot of the editor's column. Below lg only - above it the
 *  top bar's right cluster carries both, and two of each on one screen is one too many.
 *
 *  Rendered by Python as the last child of the editor surface, which is what scopes it to
 *  the editor: it is there whenever that pane is, without the top bar having to work out
 *  which view is on screen. */
export function EditorRunBar({
  submit_intent_key,
  run_intent,
  publish_label,
  publish_intent,
  has_unpublished_changes,
  cost_label,
  cost_href,
  cost_title,
  eco_cost,
}: CustomComponentProps & EditorRunBarProps) {
  const { config } = useRecipeWorkspaceContext();
  const { layout, selectLayout } = useWorkspaceLayout(config);
  const isRunning = run_intent.kind === "stop";
  const runLabel = isRunning ? "Stop this run" : "Run";
  // Show the output the moment a run starts, as the bar above does and on the same terms.
  const handleRun = () => {
    if (run_intent.kind === "run") {
      revealRunOutput(layout, config.run_layout, selectLayout);
    }
  };
  return (
    <div className="v2-editor-runbar d-lg-none">
      {!!cost_label && (
        <CostReading
          label={cost_label}
          href={cost_href}
          title={cost_title}
          eco_cost={eco_cost}
        />
      )}
      {/* Publish sits here below lg rather than in the bar above, which has no room for it
          once the view pill is there. Same intent, so it opens the same dialog. */}
      {!!publish_label && !!publish_intent && (
        <button
          type="submit"
          name={submit_intent_key}
          value={encodeSubmitIntent(publish_intent)}
          className="v2-editor-runbar-publish"
          title={
            has_unpublished_changes
              ? `${publish_label} (unpublished changes)`
              : publish_label
          }
        >
          <i className="fa-regular fa-floppy-disk" />
          <span>{publish_label}</span>
          {has_unpublished_changes && (
            <span className="gooey-topbar-dot" title="Unpublished changes" />
          )}
        </button>
      )}
      <button
        type="submit"
        name={submit_intent_key}
        value={encodeSubmitIntent(run_intent)}
        className={clsx(
          "v2-editor-runbar-run",
          isRunning && "v2-editor-runbar-run-stop"
        )}
        onClick={handleRun}
        title={runLabel}
        aria-label={runLabel}
      >
        {isRunning ? (
          <i className="fa-regular fa-xmark-large" />
        ) : (
          <i className="fa-solid fa-play" />
        )}
      </button>
    </div>
  );
}

/** The estimate, as a link to top-ups where there is one. With the run's eco figures it is a
 *  button instead, "cost / CO2e", that opens the impact modal as the top bar's does. "Est."
 *  qualifies the number rather than being part of it, so it is left out of what gets read
 *  aloud. */
function CostReading({
  label,
  href,
  title,
  eco_cost,
}: {
  label: string;
  href: string | null;
  title: string | null;
  eco_cost: EditorRunBarProps["eco_cost"];
}) {
  let tooltip = `Run cost: ${label}`;
  if (title) {
    tooltip = `${tooltip}\n${title}`;
  }
  const inner = (
    <>
      <span className="v2-editor-runbar-est">Est.</span>
      {label}
    </>
  );
  if (eco_cost) {
    return (
      <EcoCostButton
        eco_cost={eco_cost}
        tooltip={tooltip}
        className="v2-editor-runbar-cost v2-editor-runbar-cost-eco"
      >
        {inner}
        <span className="v2-editor-runbar-sep" aria-hidden="true">
          /
        </span>
      </EcoCostButton>
    );
  }
  if (href) {
    return (
      <a
        className="v2-editor-runbar-cost"
        href={href}
        title={tooltip}
        aria-label={tooltip}
      >
        {inner}
      </a>
    );
  }
  return (
    <span
      className="v2-editor-runbar-cost"
      title={tooltip}
      aria-label={tooltip}
    >
      {inner}
    </span>
  );
}

function WorkspacePane({
  className,
  role,
  node,
  onChange,
  state,
  leftControls,
  rightControls,
}: {
  className: string;
  role: "closed" | "solo" | "major" | "minor";
  node: TreeNode;
  onChange: CustomComponentProps["onChange"];
  state: CustomComponentProps["state"];
  leftControls?: ReactNode;
  rightControls?: ReactNode;
}) {
  const open = role !== "closed";
  // Applied as the node attaches rather than from an effect: an effect runs after paint,
  // which left a closed pane in the tab order for the first commit. React 17 has no `inert`
  // prop, so the attribute is still set by hand - just at the right moment.
  const paneRef = useCallback(
    (node: HTMLElement | null) => {
      if (!node) return;
      if (open) {
        node.removeAttribute("inert");
      } else {
        node.setAttribute("inert", "");
      }
    },
    [open]
  );

  return (
    <section
      ref={paneRef}
      className={clsx(
        "recipe-workspace-pane",
        className,
        `recipe-workspace-pane--${role}`,
        open && "recipe-workspace-pane--open"
      )}
      aria-hidden={!open}
    >
      {leftControls && (
        <div className="recipe-workspace-controls recipe-workspace-controls--left">
          {leftControls}
        </div>
      )}
      {rightControls && (
        <div className="recipe-workspace-controls recipe-workspace-controls--right">
          {rightControls}
        </div>
      )}
      <div className="recipe-workspace-pane-content">
        <RenderedChildren
          children={node.children}
          onChange={onChange}
          state={state}
        />
      </div>
    </section>
  );
}

export function useRecipeWorkspaceContext() {
  const value = useContext(RecipeWorkspaceContext);
  if (!value) {
    throw new Error(
      "RecipeWorkspaceContext must be used inside RecipeWorkspace"
    );
  }
  return value;
}
