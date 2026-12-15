import type { ComponentType } from "react";
import {
  AnatomySection,
  DefaultsSection,
  IseerSection,
  ShowroomSection,
  TimelineSection,
} from "./sections/airConditioners";
import { AiLabelSection, CloseSection, DemoSection } from "./sections/closing";
import {
  HiddenCostsSection,
  ScaleSection,
  TitleSection,
  TurnSection,
  WhichModelSection,
} from "./sections/opening";
import type { SectionId } from "./talk-content";
import { talk } from "./talk-content";
import type { DeckSection, SectionProps } from "./TalkDeck";
import { TalkDeck } from "./TalkDeck";

/**
 * "Beyond Accuracy: Sovereignty and the True Cost of AI" - the talk's 13 sections in
 * order, with how many builds each steps through. Copy and numbers are in talk-content.ts.
 */
export function BeyondAccuracyTalk() {
  return (
    <TalkDeck
      sections={SECTIONS}
      demoSectionId="demo"
      todoMarks={talk.showTodoMarks}
      todoLabel={talk.todoLabel}
      durationMinutes={talk.durationMinutes}
    />
  );
}

// [section, builds, Component, options]
const SECTIONS: DeckSection[] = [
  section("title", 1, TitleSection, { center: true }),
  section("whichModel", 2, WhichModelSection, { todo: true }),
  section("hiddenCosts", 5, HiddenCostsSection, { todo: true }),
  section("scale", 4, ScaleSection),
  section("turn", 2, TurnSection, { center: true }),
  section("showroom", 3, ShowroomSection),
  section("anatomy", 5, AnatomySection),
  section("iseer", 6, IseerSection),
  section(
    "timeline",
    talk.sections.timeline.milestones.length,
    TimelineSection
  ),
  section("defaults", 3, DefaultsSection, { todo: true }),
  section("demo", 1, DemoSection, { todo: true, center: true }),
  section("aiLabel", 1, AiLabelSection, { todo: true }),
  section("close", 4, CloseSection, { todo: true }),
];

function section(
  id: SectionId,
  builds: number,
  Component: ComponentType<SectionProps>,
  options: { todo?: boolean; center?: boolean } = {}
): DeckSection {
  const notes = talk.notes[id];
  return {
    id,
    title: talk.sections[id].title,
    builds,
    at: notes.at,
    notes: notes.bullets,
    Component,
    ...options,
  };
}
