import type { EcoLabelProps } from "@gooey-types/eco_label_props";
import ecocostPipeline from "./ecocost-pipeline.json";
import ecocostRuns from "./ecocost-runs.json";
import pickerSnapshot from "./model-picker-options.json";

export const talkChrome = {
  presentation: "Beyond Accuracy: Sovereignty and the True Cost of AI",
  contents: "In this talk",
  brand: "Gooey.ai",
  logo: "/talk-assets/gooey-logo.png",
  presenter: "Presenter view",
  closePresenter: "Close presenter view",
  waiting: "Waiting for the talk window…",
  panelsHidden: "Notes and timer are hidden. Press N or T to show them.",
  controls: "Scroll to read · F: fullscreen · N: notes · T: timer",
  elapsed: "Elapsed",
  target: "Target",
};

export const storyContent = {
  hero: {
    kicker: "Beyond Accuracy:",
    title: "Sovereignty and the True Cost of AI",
    timestamp: "0:00",
    byline: "Anish Saxena · Gooey.ai",
    event: "User & Agents · Lossfunk, Bengaluru · 19 Dec 2026",
    scorecard: {
      title: "How we usually pick a model",
      rows: [
        { label: "Accuracy", icon: "fa-solid fa-bullseye", known: true },
        { label: "Eco cost", icon: "fa-solid fa-leaf", known: false },
        {
          label: "Works in my language",
          icon: "fa-solid fa-language",
          known: false,
        },
        { label: "Who controls it", icon: "fa-solid fa-key", known: false },
      ],
      known: "On the leaderboard",
      unknown: "Missing",
    },
    notes: [
      "I’m Anish from Gooey.ai. Thanks for being here.",
      "Most model choices are made on one column: accuracy. This talk is about the other columns.",
    ],
  },
  work: {
    title: "We build agents that people actually use",
    nav: "What we build",
    timestamp: "0:20",
    intro:
      "At Gooey.ai, a model is one step in a workflow: an agent that answers, a tool that generates, an evaluation that scores the result.",
    agent: {
      title: "Agent",
      tagline: "Our flagship workflow",
      description:
        "Build an AI agent with a knowledge base, voice and conversation analysis, then deploy it to WhatsApp, the web or voice.",
      href: "https://gooey.ai/agent/",
      icon: "fa-solid fa-robot",
      features: [
        { icon: "fa-solid fa-book-open", label: "Knowledge base" },
        { icon: "fa-solid fa-microphone", label: "Voice" },
        { icon: "fa-brands fa-whatsapp", label: "WhatsApp" },
        { icon: "fa-solid fa-chart-line", label: "Analysis" },
      ],
    },
    cards: [
      {
        title: "Video Generation",
        description:
          "Generate video from text or images and compare outputs across models.",
        href: "https://gooey.ai/video/",
        icon: "fa-solid fa-film",
      },
      {
        title: "Evaluator",
        description:
          "Score every row of a CSV, spreadsheet or Google Sheet with an LLM.",
        href: "https://gooey.ai/eval/",
        icon: "fa-solid fa-scale-balanced",
      },
    ],
    stats: [
      {
        value: "1.2M+",
        label: "users on the Gooey.AI platform",
        source: { label: "Gooey.ai", url: "https://gooey.ai" },
      },
      {
        value: "4,500+",
        label:
          "extension agents using Farmer.Chat in Kenya and India (1 Jan 2024)",
        source: {
          label: "OpenAI case study",
          url: "https://openai.com/index/digital-green/",
        },
      },
      {
        value: "3",
        label:
          "countries where Opportunity International redeployed the Farmer.Chat recipe",
        source: {
          label: "Gooey.ai sovereignty essay",
          url: "https://gooey.ai/sovereignty",
        },
      },
    ],
    notes: [
      "Start with the Agent: knowledge base, voice, WhatsApp. That’s where most of our model choices happen.",
      "Farmer.Chat with Digital Green is the example: farmers ask by text or voice, in their language.",
      "Opportunity International forked the same recipe for Malawi, Ghana and Kenya. Hold on to that; it comes back in sovereignty.",
    ],
  },
  measure: {
    title: "What gets measured, gets built.",
    nav: "The leaderboard",
    timestamp: "2:00",
    attribution: "Gooey.ai · How Middle Powers Cooperate for AI Sovereignty",
    url: "https://gooey.ai/sovereignty",
    copy: "Leaderboards rank models on one column. Every time we build an agent, “which model?” has at least three more.",
    columns: [
      { label: "Accuracy", icon: "fa-solid fa-bullseye", ranked: true },
      { label: "Eco cost", icon: "fa-solid fa-leaf", ranked: false },
      { label: "Language & task", icon: "fa-solid fa-language", ranked: false },
      { label: "Control", icon: "fa-solid fa-key", ranked: false },
    ],
    ranked: "Ranked",
    unranked: "Not on the board",
    notes: [
      "This line is from our sovereignty essay. Labs optimise for what benchmarks reward.",
      "Today: what a single request costs the planet, and who controls the model you depend on.",
    ],
  },
  close: {
    kicker: "Next time you pick a model,",
    title: "look past the leaderboard.",
    timestamp: "14:30",
    questions: [
      "Does it work in our language, for our task?",
      "What does it cost, in money and in eco cost?",
      "Who controls it, and can we keep running without them?",
    ],
    link: "https://gooey.ai",
    linkLabel: "gooey.ai",
    qr: "/talk-assets/gooey-qr.svg",
    qrAlt: "QR code for Gooey.ai",
    notes: [
      "Three questions, every time: does it work here, what does it really cost, who controls it.",
      "A benchmark score can inform the decision. It can’t make it for you.",
    ],
  },
} as const;

type Range = { value: number; min: number; max: number };
type EcocostRun = {
  model: string;
  tokens: { input: number; output: number; cached_input: number };
  carbon: Range;
  energy: Range;
  water: Range & { data_center: Range };
  confidence: { level: string; reasons: string[] };
  grid: {
    country: string;
    carbon_intensity: Range;
    mix: Record<string, number>;
  };
};

export const ecoContent = {
  title: "Every run has a price. And an eco cost.",
  nav: "EcoCost",
  timestamp: "3:30",
  intro:
    "EcoCost is Gooey.ai’s open-source estimate of the energy, carbon and water behind each AI request. In our agent builder it sits right next to the run’s price.",
  pick: "Published example",
  panelTitle: "Run Cost & Environment Impact",
  caveat:
    "Figures from ecocost 0.2.14 (method 0.3.0), the version used in the EcoCost proposal. These are two different workloads, not a head-to-head benchmark.",
  regionTitle: "Where it runs is not who controls it.",
  regionCopy:
    "A cleaner grid lowers the eco cost. It doesn’t tell you who can read your data, change the price, or switch you off.",
  source: {
    label: "Gooey.ai · EcoCost proposal",
    url: "https://gooey.ai/ecocost",
    codeLabel: "GooeyAI/ecocost on GitHub",
    codeUrl: "https://github.com/GooeyAI/ecocost",
  },
  examples: [
    {
      id: "gpt-4o",
      label: "GPT-4o · OpenAI API",
      place: "United States",
      eco_cost: ecoLabel(ecocostRuns["gpt-4o"], {
        label: "GPT-4o",
        run_cost: "$0.00475",
        run_cost_usd: 0.00475,
      }),
      cost_note:
        "Run cost: $0.00475\nInput · 700 tokens at $2.50/M: $0.00175\nOutput · 300 tokens at $10/M: $0.003",
    },
    {
      id: "gpt-oss-20b",
      label: "gpt-oss-20b · nScale",
      place: "Norway",
      eco_cost: ecoLabel(ecocostRuns["gpt-oss-20b"], {
        label: "gpt-oss-20b",
        run_cost: "Varies by host",
        run_cost_usd: null,
      }),
      cost_note:
        "Open weights: the price depends on who hosts the model, or on your own hardware.",
    },
  ],
  notes: [
    "This is the same panel our agent builder opens next to a run’s price. Drag the slider from one turn to a million.",
    "Switch to gpt-oss-20b in Norway: a smaller open model on a hydro grid. Different workload, so don’t read it as a ranking.",
    "The grid mix shows where the electricity comes from. Next: how those numbers are worked out.",
  ],
};

export const methodContent = {
  title: "How EcoCost turns tokens into grams",
  nav: "How it’s calculated",
  timestamp: "5:30",
  intro:
    "There’s no meter on someone else’s GPU, so EcoCost estimates. Every step is plain arithmetic over a range, and every input in the repo has a source and a confidence tier.",
  pick: "Where the request runs",
  pipeline: ecocostPipeline,
  regions: [
    { id: "mumbai", label: "Mumbai", country: "IN" },
    { id: "virginia", label: "US · Virginia", country: "US" },
    { id: "london", label: "UK · London", country: "GB" },
  ],
  request: "One request to",
  steps: {
    work: {
      title: "Work",
      unit: "H100-seconds",
      formula:
        "tokens × 2 FLOPs × active parameters ÷ (H100 peak × utilization)",
    },
    energy: {
      title: "Energy",
      unit: "at the meter",
      formula: "× chip power × serving overhead × data-centre PUE",
    },
    carbon: {
      title: "Carbon",
      unit: "CO₂e",
      formula: "× the grid’s carbon intensity, + the chips’ embodied carbon",
    },
    water: {
      title: "Water",
      unit: "cooling + power plant",
      formula: "IT energy × WUE, + water used to generate the electricity",
    },
  },
  same: "Same in every region",
  changed: "Changes with the grid",
  confidenceTitle: "Confidence",
  confidenceCopy:
    "The likely range is kept from start to finish. Its spread sets the label, and each assumed input is listed as a reason.",
  pickerLink:
    "The model picker’s CO₂e chip is this same estimate for 1M output tokens.",
  sources: [
    {
      label: "METHODOLOGY.md",
      url: "https://github.com/GooeyAI/ecocost/blob/main/METHODOLOGY.md",
    },
    {
      label: "The pipeline in calc.py",
      url: "https://github.com/GooeyAI/ecocost/blob/main/ecocost/calc.py",
    },
  ],
  notes: [
    "Four steps. Tokens become GPU work, work becomes energy, energy becomes carbon and water.",
    "Switch Mumbai to London. Work and energy don’t move; only the grid does, and carbon drops by two-thirds.",
    "It says low confidence and tells you why: Anthropic doesn’t publish the model size or chips.",
  ],
};

export const sovereigntyContent = {
  title: "Sovereignty is the ability to choose",
  nav: "Sovereignty",
  timestamp: "8:00",
  quote:
    "A model that can solve English coding challenges, but can’t provide reasonable farming advice in Indic languages when 65% of Indians work in agriculture and related industries, by definition can’t be very useful to most Indians.",
  attribution: "Sean Blagsvedt & Archana Prasad, Gooey.ai",
  url: "https://gooey.ai/sovereignty",
  pillars: [
    {
      icon: "fa-solid fa-language",
      title: "Does it work here?",
      copy: "Reflective of local languages, culture and productivity needs. Test the real task in the real language.",
    },
    {
      icon: "fa-solid fa-eye-slash",
      title: "Who sets the terms?",
      copy: "Not extractive, surveilled nor suspendable by other nations. Know where requests go and who can change the rules.",
    },
    {
      icon: "fa-solid fa-code-fork",
      title: "Can it spread?",
      copy: "Open recipes travel. Opportunity International forked Farmer.Chat into Ulangizi (Malawi), Farmer AI (Ghana) and DigiFarm (Kenya).",
    },
  ],
  source: "Read the essay: How Middle Powers Cooperate for AI Sovereignty",
  notes: [
    "Sovereignty isn’t building everything yourself. It’s keeping the ability to choose and to switch.",
    "Read the farming quote. A great English coding model can still fail most Indians.",
    "The Farmer.Chat fork is sovereignty in practice: the recipe was open, so others could adapt it.",
  ],
};

const pickerOptions = pickerSnapshot.options;

export const pickerContent = {
  title: "Pick the model. Then pick where it runs.",
  nav: "Model picker",
  timestamp: "10:00",
  intro:
    "Gooey’s model picker now lists every region a model is offered in. Choosing a region saves that region’s model as the agent’s model, so the run, its bill and its CO₂e follow the choice.",
  options: pickerOptions,
  selected:
    pickerOptions.find(({ label }) => label === "Claude Sonnet 5") ||
    pickerOptions[0],
  efforts: { low: "Low", medium: "Medium", high: "High" },
  co2eMethodologyUrl:
    "https://github.com/GooeyAI/ecocost/blob/main/METHODOLOGY.md",
  optionsUrl: "/__/talk/model-picker-options",
  snapshot: `Live catalog from gooey.ai, saved ${new Date(
    pickerSnapshot.fetched_at
  ).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "Asia/Kolkata",
  })}.`,
  savedTitle: "What the agent saves",
  saved: {
    model: "selected_model",
    region: "Runs in",
    price: "Price per 1M tokens (in · out)",
    co2e: "CO₂e per 1M output tokens",
    zdr: "Zero data retention",
  },
  global: "Global",
  yes: "Yes",
  no: "No",
  unknown: "Not estimated",
  spreadTitle: "Same model, different grid",
  steps: [
    "Open the picker and search for a model.",
    "Filter Region to EU, then switch on ZDR.",
    "Compare the region cards’ price and CO₂e, then press Use model.",
  ],
  notes: [
    "This shipped last month: a model offered in several regions gets one card per region.",
    "Filter to EU and zero data retention. That’s ‘who sets the terms’ as a filter.",
    "Each card carries its own price and CO₂e, from the same EcoCost estimate we just walked through.",
  ],
};

export const compareContent = {
  title: "Try it: translate a farm advisory",
  nav: "Try it",
  timestamp: "12:00",
  intro:
    "You need to send an English agricultural advisory to farmers. Pick the language, then decide whether you must be able to run the model without its original provider.",
  language: "Target language",
  languages: [
    { id: "hindi", label: "Hindi", code: "hin_Deva" },
    { id: "kannada", label: "Kannada", code: "kan_Knda" },
  ],
  requirement: "Require a self-run option",
  optional: "Showing API-only and self-run options.",
  required:
    "API-only options are out. You still need to test quality and operate the fallback.",
  test: "Before you ship: check that quantities, units and timing survive translation, and have a fluent reviewer read it in context.",
  cost: "Price",
  energy: "EcoCost energy",
  quality: "What to evaluate",
  deployment: "Deployment",
  selfRun: "Open weights · can run independently",
  hosted: "OpenAI-hosted API only",
  selfHostCost: "Depends on your hardware or host.",
  noEnergy: "No published EcoCost run yet.",
  caveat:
    "Sources are linked on each card. Different token counts and deployments; this isn’t a quality ranking.",
  prompt: "Prompt it to translate into",
  translation: "Dedicated English → Indic translation model · target",
  costPerThousand: "per 1,000 requests (700 in / 300 out)",
  input: "in",
  output: "out tokens",
  notes: [
    "Choose Hindi or Kannada and ask what a fluent reviewer would check.",
    "Turn on the self-run requirement. GPT-4o drops out even though it may translate well.",
    "Model cards describe capabilities. Only your own evaluation tells you which one is best here.",
  ],
};

type Model = {
  id: string;
  title: string;
  icon: string;
  canSelfRun: boolean;
  method: "prompt" | "translation";
  deployment: string;
  source: { label: string; url: string };
  price?: { inputPerMillion: number; outputPerMillion: number };
  run?: { input: number; output: number; energy: string };
};

export const models: readonly Model[] = [
  {
    id: "gpt-4o",
    title: "GPT-4o",
    icon: "fa-solid fa-cloud",
    canSelfRun: false,
    method: "prompt",
    deployment: compareContent.hosted,
    price: { inputPerMillion: 2.5, outputPerMillion: 10 },
    run: { input: 700, output: 300, energy: "0.26 Wh" },
    source: {
      label: "OpenAI model and pricing",
      url: "https://platform.openai.com/docs/models/gpt-4o",
    },
  },
  {
    id: "gpt-oss-20b",
    title: "gpt-oss-20b",
    icon: "fa-solid fa-server",
    canSelfRun: true,
    method: "prompt",
    deployment: compareContent.selfRun,
    run: { input: 2100, output: 219, energy: "22 mWh" },
    source: {
      label: "OpenAI model release",
      url: "https://openai.com/index/introducing-gpt-oss/",
    },
  },
  {
    id: "indictrans2",
    title: "IndicTrans2",
    icon: "fa-solid fa-language",
    canSelfRun: true,
    method: "translation",
    deployment: "AI4Bharat · open translation weights",
    source: {
      label: "AI4Bharat model card",
      url: "https://huggingface.co/ai4bharat/indictrans2-en-indic-dist-200M",
    },
  },
];

export const talkSections = [
  section("hero", storyContent.hero.title, storyContent.hero),
  section("work", storyContent.work.title, storyContent.work),
  section("measure", storyContent.measure.title, storyContent.measure),
  section("ecocost", ecoContent.title, ecoContent),
  section("sovereignty", sovereigntyContent.title, sovereigntyContent),
  section("compare", compareContent.title, compareContent),
  section("close", storyContent.close.title, storyContent.close),
] as const;

export type SectionId = (typeof talkSections)[number]["id"];

function section<Id extends string>(
  id: Id,
  title: string,
  copy: { timestamp: string; nav?: string; notes: readonly string[] }
) {
  return { id, title, time: copy.timestamp, nav: copy.nav, notes: copy.notes };
}

function ecoLabel(
  run: EcocostRun,
  cost: Pick<EcoLabelProps, "run_cost" | "run_cost_usd"> & { label: string }
): EcoLabelProps {
  return {
    confidence: run.confidence.level as EcoLabelProps["confidence"],
    reasons: run.confidence.reasons,
    models: [
      {
        model_id: run.model,
        label: cost.label,
        input_tokens: run.tokens.input,
        output_tokens: run.tokens.output,
        cached_input_tokens: run.tokens.cached_input,
      },
    ],
    co2e_grams: run.carbon.value,
    co2e_min: run.carbon.min,
    co2e_max: run.carbon.max,
    energy_wh: run.energy.value,
    water_ml: run.water.value,
    water_data_center_ml: run.water.data_center.value,
    region: {
      country_code: run.grid.country,
      assumption: null,
      gco2e_per_kwh: run.grid.carbon_intensity.value,
      gco2e_per_kwh_min: run.grid.carbon_intensity.min,
      gco2e_per_kwh_max: run.grid.carbon_intensity.max,
      mix: run.grid.mix,
    },
    run_cost: cost.run_cost,
    run_cost_usd: cost.run_cost_usd,
    methodology_url: "https://github.com/GooeyAI/ecocost",
    run_by: null,
    charged_to: null,
    balance: null,
    balance_url: null,
  };
}
