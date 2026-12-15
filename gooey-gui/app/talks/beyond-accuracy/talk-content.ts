/**
 * Every word, number and source in the talk. Edit this file, not the components.
 *
 * Three kinds of numbers live here, and the slides say which is which:
 *  - FACTS: sourced, cited on screen (see `sources`). Do not change without a source.
 *  - TODO: Gooey product data still to fill in. Each one is marked `// TODO`, and while
 *    `showTodoMarks` is true the stage shows a small "TODO data" chip on any slide that
 *    still uses one.
 *  - ILLUSTRATIVE: made-up numbers that show a shape, labelled "Illustrative" on screen.
 */

export type LangId = "en" | "hi" | "kn";
export type TaskId = "support" | "summarise" | "translate";

export type TalkModel = {
  id: string;
  label: string;
  creator: string;
  /** a single benchmark score, 0-100: the only thing section 2 sorts by */
  accuracy: number; // TODO
  /** ₹ per 1,000 queries at the default task */
  inrPer1k: number; // TODO
  /** Wh per 1,000 queries at the default task (EcoCost energy) */
  whPer1k: number; // TODO
  /** quality in a language, 0-100 */
  quality: Record<LangId, number>; // TODO
  builtIn: string; // TODO
  /** ISO 3166-1 alpha-2, for the flag chip */
  countryCode: string; // TODO
  controlledBy: string; // TODO
  /** sovereignty, 1-5 stars: where it runs and who can change or switch it off */
  sovereignty: number; // TODO
  /** the model picker's own price string, "$in · $out" per 1M tokens */
  price: string; // TODO
  /** the model picker's CO2e readout per 1M output tokens */
  co2e: string; // TODO
};

export const talk = {
  meta: {
    title: "Beyond Accuracy: Sovereignty and the True Cost of AI",
    speaker: "Anish Saxena",
    org: "Gooey.ai",
    event: "User & Agents Bengaluru",
    date: "19 Dec 2026",
  },

  /** shows a "TODO data" chip on slides that still use placeholder product data */
  showTodoMarks: true,

  /** the talk's length, for the timer and speaker notes */
  durationMinutes: 15,

  /**
   * How a number becomes 1-5 stars on the AI label (sections 12 and 13). Each list holds the
   * cut-offs for 5, 4, 3 and 2 stars; anything past the last is 1 star. TODO: replace with
   * the bands EcoCost publishes.
   */
  ratingBands: {
    /** quality, 0-100: at least this many points */
    quality: [85, 75, 65, 55],
    /** ₹ per 1,000 queries: at most this much */
    inrPer1k: [25, 75, 150, 300],
    /** Wh per 1,000 queries: at most this much */
    whPer1k: [150, 400, 800, 1500],
  },

  sources: {
    pibStarLabels: {
      short: "PIB, Ministry of Power",
      text: "Press Information Bureau (PIB), Ministry of Power: BEE star labelling for room air conditioners",
    },
    pibIseer: {
      short: "PIB",
      text: "Press Information Bureau (PIB): ISEER for inverter air conditioners",
    },
    pibDefault: {
      short: "PIB",
      text: "Press Information Bureau (PIB): default temperature setting of 24°C for room air conditioners",
    },
    dteHours: {
      short: "Down To Earth / CSE",
      text: "Down To Earth / Centre for Science and Environment: the label's annual kWh assumes about 1,600 hours of cooling a year",
    },
    bee2026: {
      short: "BEE norms, via manufacturers",
      text: "BEE 2026 star-rating norms, as reported by manufacturers: an older 5-star rating corresponds to 4-star",
    },
    iea: {
      short: "IEA, Energy and AI (2025)",
      text: "International Energy Agency, Energy and AI (2025)",
    },
  },

  /** the model list for sections 2, 3 and 13 - all placeholder data */
  models: [
    {
      id: "model-a",
      label: "Frontier Model A", // TODO
      creator: "US lab", // TODO
      accuracy: 92, // TODO
      inrPer1k: 420, // TODO
      whPer1k: 1800, // TODO
      quality: { en: 92, hi: 71, kn: 58 }, // TODO
      builtIn: "United States", // TODO
      countryCode: "US", // TODO
      controlledBy: "A private US company", // TODO
      sovereignty: 1, // TODO
      price: "$3 · $15", // TODO
      co2e: "1.9 kg", // TODO
    },
    {
      id: "model-b",
      label: "Frontier Model B", // TODO
      creator: "US lab", // TODO
      accuracy: 90, // TODO
      inrPer1k: 310, // TODO
      whPer1k: 1500, // TODO
      quality: { en: 90, hi: 74, kn: 61 }, // TODO
      builtIn: "United States", // TODO
      countryCode: "US", // TODO
      controlledBy: "A private US company", // TODO
      sovereignty: 1, // TODO
      price: "$2.50 · $10", // TODO
      co2e: "1.6 kg", // TODO
    },
    {
      id: "model-c",
      label: "Open Model C", // TODO
      creator: "Open weights", // TODO
      accuracy: 86, // TODO
      inrPer1k: 60, // TODO
      whPer1k: 520, // TODO
      quality: { en: 86, hi: 76, kn: 66 }, // TODO
      builtIn: "France", // TODO
      countryCode: "FR", // TODO
      controlledBy: "Open weights - you can host it", // TODO
      sovereignty: 4, // TODO
      price: "$0.40 · $1.20", // TODO
      co2e: "0.4 kg", // TODO
    },
    {
      id: "model-d",
      label: "Indic Model D", // TODO
      creator: "Indian lab", // TODO
      accuracy: 81, // TODO
      inrPer1k: 35, // TODO
      whPer1k: 300, // TODO
      quality: { en: 81, hi: 84, kn: 80 }, // TODO
      builtIn: "India", // TODO
      countryCode: "IN", // TODO
      controlledBy: "An Indian company, hosted in India", // TODO
      sovereignty: 5, // TODO
      price: "$0.20 · $0.60", // TODO
      co2e: "0.2 kg", // TODO
    },
    {
      id: "model-e",
      label: "Global Model E", // TODO
      creator: "Chinese lab", // TODO
      accuracy: 88, // TODO
      inrPer1k: 90, // TODO
      whPer1k: 900, // TODO
      quality: { en: 88, hi: 70, kn: 55 }, // TODO
      builtIn: "China", // TODO
      countryCode: "CN", // TODO
      controlledBy: "Open weights, foreign API by default", // TODO
      sovereignty: 3, // TODO
      price: "$0.60 · $2.20", // TODO
      co2e: "0.9 kg", // TODO
    },
    {
      id: "model-f",
      label: "Small Model F", // TODO
      creator: "Open weights", // TODO
      accuracy: 78, // TODO
      inrPer1k: 12, // TODO
      whPer1k: 90, // TODO
      quality: { en: 78, hi: 69, kn: 60 }, // TODO
      builtIn: "United States", // TODO
      countryCode: "US", // TODO
      controlledBy: "Open weights - runs on one GPU", // TODO
      sovereignty: 4, // TODO
      price: "$0.05 · $0.20", // TODO
      co2e: "0.05 kg", // TODO
    },
  ] as TalkModel[],

  languages: [
    { id: "en", label: "English" },
    { id: "hi", label: "Hindi" },
    { id: "kn", label: "Kannada" },
  ] as Array<{ id: LangId; label: string }>,

  todoLabel: "TODO data",
  illustrative: "Illustrative",

  sections: {
    title: {
      title: "Title",
      heading: "Beyond Accuracy",
      subheading: "Sovereignty and the True Cost of AI",
    },

    whichModel: {
      title: "Which model?",
      heading: "Which model?",
      pickerTitle: "Choose a model",
      listOverline: "Sorted by accuracy",
      accuracyLabel: "Accuracy",
      caption: "This is how most of us choose.",
    },

    hiddenCosts: {
      title: "Hidden costs",
      heading: "What the accuracy score doesn't show",
      prompt: "Pick a model",
      defaultModelId: "model-a",
      layers: {
        cost: { label: "Cost", unit: "per 1,000 queries" },
        energy: { label: "Energy", unit: "per 1,000 queries" },
        language: { label: "Score in my language", unit: "out of 100" },
        sovereignty: {
          label: "Where was it built? Who controls it?",
          builtLabel: "Built in",
          controlLabel: "Controlled by",
        },
      },
    },

    scale: {
      title: "Scale",
      heading: "Now multiply by a billion queries",
      unit: "TWh a year",
      bars: {
        today: {
          label: "Data centres today",
          note: "Less than half of 2030",
          // drawn below half of 945, as "more than double" implies
          share: 0.45,
        },
        dc2030: {
          label: "Data centres, 2030 (projected)",
          valueTwh: 945,
          valueText: "≈ 945 TWh",
        },
        japan: {
          label: "Japan's total electricity use today",
          note: "slightly less",
          // IEA: 945 TWh is "slightly more than" Japan's total - drawn just short of it
          share: 0.96,
        },
      },
      driver: "AI is the main driver.",
      sourceKey: "iea",
    },

    turn: {
      title: "Turn",
      line: "We've been here before.",
    },

    showroom: {
      title: "AC showroom",
      heading: "Which one would you buy?",
      illustrativeNote: "Illustrative numbers",
      voteHint: "Press 1 or 2 to vote",
      voteBadge: "Your pick",
      tonnage: "1.5 ton split",
      priceInr: 38000, // ILLUSTRATIVE
      tariffInrPerKwh: 8, // ILLUSTRATIVE
      years: 10,
      billLabel: "Electricity bill per year",
      gapLabel: "Difference per year",
      gapYearsLabel: "Over 10 years",
      cards: [
        { id: "x", name: "Cooler X", stars: 1, kwhPerYear: 1400 }, // ILLUSTRATIVE
        { id: "y", name: "Cooler Y", stars: 5, kwhPerYear: 800 }, // ILLUSTRATIVE
      ],
    },

    anatomy: {
      title: "Star label",
      heading: "Anatomy of a star label",
      label: {
        title: "Room air conditioner",
        subtitle: "1.5 ton split · illustrative",
        stars: 5,
        kwhPerYear: "800 kWh per year", // ILLUSTRATIVE
        hours: "Assumes ~1,600 hours of use per year",
        validity: "Valid: Jan 2026 – Dec 2027", // ILLUSTRATIVE
      },
      parts: [
        "Stars, 1 to 5",
        "Energy per year",
        "Stated assumptions",
        "Validity period",
      ],
      rowLabels: {
        energy: "Energy",
        assumptions: "Assumption",
        validity: "Validity",
      },
      mapping: {
        heading: "For AI",
        caption:
          "For AI: the same label, with EcoCost - and our assumptions on it.",
        energy: "kWh per year → EcoCost per 1,000 queries",
        assumptions: "Stated assumptions → we show ours too",
      },
      sourceKeys: ["dteHours"],
    },

    iseer: {
      title: "ISEER",
      heading: "Rated in a lab. Used in Indian heat.",
      illustrativeNote: "Illustrative curves",
      temperature: {
        min: 25,
        max: 45,
        /** builds step the slider to these */
        stops: [25, 35, 45],
        labLabel: "Lab-tested rating",
        realLabel: "Real-world, in Indian heat",
        axisLabel: "Outdoor temperature",
        yLabel: "Efficiency (100 = lab rating)",
        unit: "°C",
        /** efficiency index (100 = rated) at each temperature - ILLUSTRATIVE */
        real: [
          [25, 100],
          [30, 99],
          [35, 95],
          [38, 89],
          [41, 81],
          [45, 68],
        ] as Array<[number, number]>,
      },
      language: {
        toggleLabel: "Languages",
        labLabel: "Benchmark score (English test)",
        realLabel: "Quality in this language",
        axisLabel: "Language",
        yLabel: "Quality (100 = English benchmark)",
        /** ILLUSTRATIVE */
        points: [
          { label: "English", value: 100 },
          { label: "Hindi", value: 86 },
          { label: "Bengali", value: 82 },
          { label: "Kannada", value: 74 },
          { label: "Tulu", value: 52 },
        ],
      },
      toggle: { temperature: "Temperature", language: "Language" },
      caption: "Test where you live.",
      iseerNote: "ISEER accounts for India's varying temperatures.",
      sourceKeys: ["pibIseer"],
    },

    timeline: {
      title: "Timeline",
      heading: "How India raised the bar on ACs",
      milestones: [
        {
          year: "2006",
          text: "Voluntary star labels for fixed-speed room ACs",
          lesson: "Labels start voluntary",
          sourceKey: "pibStarLabels",
        },
        {
          year: "2009",
          text: "Mandatory from 12 Jan 2009",
          sourceKey: "pibStarLabels",
        },
        {
          year: "2015",
          text: "ISEER introduced, voluntary, for inverter ACs (June)",
          sourceKey: "pibIseer",
        },
        {
          year: "2018",
          text: "ISEER mandatory from 1 Jan 2018",
          sourceKey: "pibIseer",
        },
        {
          year: "2020",
          text: "24°C default setting mandatory from 1 Jan 2020",
          lesson: "Defaults matter",
          sourceKey: "pibDefault",
        },
        {
          year: "2026",
          text: "Stricter norms: an older 5-star is now 4-star",
          lesson: "The bar keeps rising",
          sourceKey: "bee2026",
        },
      ],
      label: { title: "Same AC", before: "Old norms", after: "2026 norms" },
    },

    defaults: {
      title: "Defaults",
      heading: "What happens when nobody changes the setting?",
      thermostat: {
        label: "Room AC",
        defaultC: 24,
        minC: 16,
        maxC: 30,
        chip: "Default",
      },
      picker: {
        label: "Good enough for this task",
        chip: "Default",
        effort: "Smallest model that passes",
      },
      caption: "Defaults are policy.",
      sourceKeys: ["pibDefault"],
    },

    demo: {
      title: "Live demo",
      heading: "Live: the sovereign model picker + EcoCost",
      /** TODO: the local URL of the demo app. Opens in a new tab. */
      url: "http://localhost:3000/", // TODO
      button: "Open the live demo",
      hint: "Enter opens · B shows the backup screenshot",
      fallbackLabel: "Backup screenshot",
      /** TODO: replace with a real screenshot, same folder, any image type */
      fallbackAlt: "Screenshot of the Gooey model picker with EcoCost",
    },

    aiLabel: {
      title: "AI star label",
      heading: "A star label for AI",
      taskLabel: "Task",
      languageLabel: "Language",
      /** the three models on the label */
      modelIds: ["model-a", "model-c", "model-d"],
      defaultTask: "support" as TaskId,
      defaultLanguage: "kn" as LangId,
      tasks: [
        // cost and energy scale with tokens per query; quality with how hard the task is
        {
          id: "support",
          label: "Customer support",
          tokenFactor: 1,
          qualityFactor: 1,
        },
        {
          id: "summarise",
          label: "Summarise a document",
          tokenFactor: 3,
          qualityFactor: 0.97,
        },
        {
          id: "translate",
          label: "Translate",
          tokenFactor: 1.5,
          qualityFactor: 0.93,
        },
      ] as Array<{
        id: TaskId;
        label: string;
        tokenFactor: number;
        qualityFactor: number;
      }>,
      rows: {
        quality: "Quality in",
        cost: "Cost",
        energy: "EcoCost (energy)",
        sovereignty: "Sovereignty",
        per1k: "per 1,000 queries",
      },
      assumptions:
        "Assumes ~500 tokens per query, Indian grid average. Our assumptions are published with every estimate.", // TODO
    },

    close: {
      title: "Close",
      overlineBefore: "Sorted by accuracy",
      overlineAfter: "Sorted by the full label",
      line: "Next time you pick a model, look for the stars.",
      /** the label the list is re-sorted by uses this language and task */
      language: "kn" as LangId,
      task: "support" as TaskId,
      url: "https://gooey.ai",
      urlText: "gooey.ai",
      thanks: "Thank you",
    },
  },

  /**
   * Speaker notes: `at` is the target time to be on that section (mm:ss), shown in the notes
   * panel beside the elapsed time.
   */
  notes: {
    title: {
      at: "0:00",
      bullets: [
        "Hi, I'm Anish from Gooey.ai. We help teams build AI agents, mostly in India.",
        "Fifteen minutes on one question: how do you choose a model?",
      ],
    },
    whichModel: {
      at: "0:30",
      bullets: [
        "Here are six models. Which one do you pick?",
        "Most of us sort by one number: accuracy on a leaderboard.",
        "Pause. Let the caption land.",
      ],
    },
    hiddenCosts: {
      at: "2:00",
      bullets: [
        "Click the top model. Each → adds one layer.",
        "₹ per 1,000 queries, then energy - that's the bill nobody shows.",
        "Toggle Hindi / Kannada (H / K): the score drops in our languages.",
        "Last layer: who built it, who can switch it off.",
      ],
    },
    scale: {
      at: "3:45",
      bullets: [
        "IEA: data centres more than double to about 945 TWh by 2030.",
        "That's slightly more than all of Japan uses today.",
        "AI is the main driver. Source on screen.",
      ],
    },
    turn: {
      at: "5:00",
      bullets: [
        "Slow down. One line.",
        "We've solved this kind of problem before - with air conditioners.",
      ],
    },
    showroom: {
      at: "6:00",
      bullets: [
        "Two ACs, same tonnage, same price. Ask the room to vote; press 1 or 2.",
        "Reveal: one is 1-star, one is 5-star.",
        "The bill counter is ILLUSTRATIVE numbers - say so out loud.",
      ],
    },
    anatomy: {
      at: "7:00",
      bullets: [
        "Build the label: stars, kWh per year, the ~1,600 hours assumption, validity.",
        "The assumption is printed on the label. That's the point.",
        "Last build: kWh/year maps to EcoCost; stated assumptions - we show ours too.",
      ],
    },
    iseer: {
      at: "8:00",
      bullets: [
        "ISEER exists because India isn't a lab at 25°C. Builds move to 35°C, then 45°C.",
        "Lab rating stays flat; real-world efficiency drops. Illustrative curves.",
        "Toggle to languages (L): same shape. Benchmarks are the lab. ↑/↓ moves the slider.",
        "Test where you live - that's sovereignty.",
      ],
    },
    timeline: {
      at: "9:00",
      bullets: [
        "Labels started voluntary in 2006, mandatory in 2009.",
        "ISEER 2015 voluntary, 2018 mandatory. 24°C default in 2020.",
        "2026: the 5-star you bought is a 4-star now. The bar keeps rising.",
      ],
    },
    defaults: {
      at: "9:40",
      bullets: [
        "Every AC ships at 24°C. Most people never change it. ↑/↓ moves it.",
        "Our picker defaults to 'good enough for this task', not the biggest model.",
        "Defaults are policy.",
      ],
    },
    demo: {
      at: "10:00",
      bullets: [
        "Enter opens the live app in a new tab. Switch back with the clicker afterwards.",
        "Show the model picker's region chips and the EcoCost readout.",
        "If anything fails: press B for the screenshot and keep talking.",
      ],
    },
    aiLabel: {
      at: "13:00",
      bullets: [
        "Same label, for AI. Keys 1-3 pick the task; E / H / K pick the language.",
        "Quality in this language, ₹, EcoCost, sovereignty.",
        "Same visual as the AC label - that rhyme is deliberate.",
      ],
    },
    close: {
      at: "14:30",
      bullets: [
        "Back to the first list. → re-sorts it by the full label.",
        "Next time you pick a model, look for the stars.",
        "QR goes to gooey.ai. Thank you.",
      ],
    },
  },
} as const;

export type SectionId = keyof typeof talk.sections;
