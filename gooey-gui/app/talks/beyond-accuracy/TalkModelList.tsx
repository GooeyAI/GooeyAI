import type {
  ModelPickerOption,
  ModelPickerRegion,
} from "@gooey-types/model_picker_props";
import clsx from "clsx";
import type { ReactNode } from "react";
import { ModelRow } from "~/components/ModelPicker";
import type { TalkModel } from "./talk-content";
import { talk } from "./talk-content";

/**
 * The model picker's list pane, built from its real `ModelRow`, with a score column on the
 * right. Rows keep one DOM node per model and move by transform, so a new `order` slides
 * them into place (section 13's re-sort).
 */
export function TalkModelList({
  order,
  score,
  overline,
  header,
  withMetrics = false,
  selectedId,
  onSelect,
}: {
  order: TalkModel[];
  score: (model: TalkModel) => ReactNode;
  overline: ReactNode;
  /** the picker dialog's title bar; leave out to save the height */
  header?: ReactNode;
  /** the picker's price, CO2e and region chips under each name */
  withMetrics?: boolean;
  selectedId?: string;
  onSelect?: (id: string) => void;
}) {
  const rowHeight = withMetrics ? 64 : 48;
  return (
    <div className="talk-picker">
      {header && (
        <div className="gooey-model-picker-header">
          <i className="fa-solid fa-robot" aria-hidden="true" />
          <h2>{header}</h2>
        </div>
      )}
      <div className="gooey-model-list-overline">{overline}</div>
      <div
        className="talk-picker-list"
        role="listbox"
        aria-label="Models"
        style={{ height: order.length * rowHeight }}
      >
        {/* in the content file's order, so each model keeps its node while it moves */}
        {talk.models.map((model) => {
          const index = order.findIndex((m) => m.id === model.id);
          if (index === -1) return null;
          const option = toPickerOption(model, withMetrics);
          return (
            <div
              key={model.id}
              className={clsx(
                "talk-model-item",
                model.id === selectedId && "talk-model-item-selected"
              )}
              style={{
                height: rowHeight,
                transform: `translateY(${index * rowHeight}px)`,
              }}
            >
              <ModelRow
                option={option}
                region={withMetrics ? option.regions[0] : undefined}
                selected={model.id === selectedId}
                onSelect={() => onSelect?.(model.id)}
                onConfirm={() => onSelect?.(model.id)}
              />
              <div className="talk-model-score">{score(model)}</div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

// the picker's own option shape; no icon URL, so rows draw the robot icon offline
function toPickerOption(
  model: TalkModel,
  withMetrics: boolean
): ModelPickerOption {
  const region: ModelPickerRegion = {
    name: model.id,
    label: model.builtIn,
    country_code: model.countryCode,
    area: null,
    price: withMetrics ? model.price : null,
    co2e: withMetrics ? model.co2e : null,
    zero_data_retention: false,
  };
  return {
    name: model.id,
    label: model.label,
    description: "",
    creator: model.creator,
    featured: false,
    icon_url: null,
    price: region.price,
    co2e: region.co2e,
    context_window: 0,
    reasoning: false,
    inputs: ["text"],
    outputs: ["text"],
    // without metrics the row would list the region as "+ elsewhere"
    regions: withMetrics ? [region] : [],
  };
}
