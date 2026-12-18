import assert from "node:assert/strict";
import puppeteer from "puppeteer";

const url = new URL(
  process.env.TALK_URL || "http://localhost:3000/beyond-accuracy"
);
const sections = [
  "hero",
  "work",
  "measure",
  "ecocost",
  "sovereignty",
  "compare",
  "close",
];

await main();

async function main() {
  const browser = await puppeteer.launch({
    executablePath: process.env.CHROME_PATH,
    args: ["--no-sandbox"],
  });
  try {
    await verifyTalk(browser, 1920, 1080);
    await verifyTalk(browser, 1280, 720, true);
    await verifyTalk(browser, 390, 844, true);
    await verifyWithoutJavaScript(browser);
  } finally {
    await browser.close();
  }
}

async function verifyTalk(browser, width, height, reduceMotion = false) {
  const page = await browser.newPage();
  const problems = await blockExternalRequests(page);
  await page.setViewport({ width, height });
  if (reduceMotion) {
    await page.emulateMediaFeatures([
      { name: "prefers-reduced-motion", value: "reduce" },
    ]);
  }
  await page.goto(url.href, { waitUntil: "networkidle0" });
  await assertArticle(page);
  await page.mouse.move(width / 2, height / 2);
  await page.mouse.wheel({ deltaY: 251 });
  await page.waitForFunction(() => window.scrollY >= 200);
  const wheelTop = await page.evaluate(() => window.scrollY);
  await page.keyboard.press("PageDown");
  await page.waitForFunction(
    (initialY) => window.scrollY > initialY + innerHeight * 0.75,
    {},
    wheelTop
  );

  await page.evaluate(() => {
    window.talkBarStarts = 0;
    document
      .querySelector("#measure")
      .addEventListener("animationstart", (event) => {
        if (event.animationName === "talk-bar") window.talkBarStarts++;
      });
  });
  await page.click('nav a[href="#measure"]');
  await page.waitForFunction(() => location.hash === "#measure");
  await page.waitForSelector("#measure .talk-entered");
  if (!reduceMotion)
    await page.waitForFunction(() => window.talkBarStarts === 3);
  assert.equal(
    await page.$eval(
      "#measure [data-ranked=true] .talk-column-bars span",
      (bar) => getComputedStyle(bar).animationName
    ),
    reduceMotion ? "none" : "talk-bar"
  );
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.$eval("#measure", (section) => section.scrollIntoView());
  assert.equal(
    await page.evaluate(() => window.talkBarStarts),
    reduceMotion ? 0 : 3
  );

  const turns = () =>
    page.$eval(
      "#ecocost .gooey-eco-slider-value > span:last-child",
      (value) => value.textContent
    );
  const firstTurns = await turns();
  await page.focus("#ecocost input[type=range]");
  await page.keyboard.press("End");
  await page.waitForFunction(
    (initial) =>
      document.querySelector(
        "#ecocost .gooey-eco-slider-value > span:last-child"
      ).textContent !== initial,
    {},
    firstTurns
  );
  const example = 'input[name="talk-ecocost-example"]';
  await page.focus(`${example}:checked`);
  await page.keyboard.press("ArrowDown");
  await page.waitForFunction(() =>
    document.querySelector("#ecocost").textContent.includes("Varies by host")
  );
  assert.equal(await turns(), firstTurns, "A new example starts at one turn");

  const language = 'input[name="talk-compare-language"]';
  await page.focus(`${language}:checked`);
  await page.keyboard.press("ArrowRight");
  await page.waitForFunction(() =>
    document.querySelector("#compare").textContent.includes("kan_Knda")
  );
  const checkbox = "#compare input[type=checkbox]";
  assert.equal(
    await page.$$eval("#compare article", (cards) => cards.length),
    3
  );
  await page.focus(checkbox);
  await page.keyboard.press("Space");
  assert.deepEqual(await cardNames(page), ["gpt-oss-20b", "IndicTrans2"]);
  await page.keyboard.press("Space");
  assert.deepEqual(await cardNames(page), [
    "GPT-4o",
    "gpt-oss-20b",
    "IndicTrans2",
  ]);

  if (!reduceMotion) await assertPresenter(page, browser, problems);
  assert.deepEqual(problems, []);
  await page.close();
  console.log(
    `Talk passed at ${width}×${height}${reduceMotion ? " with reduced motion" : ""}`
  );
}

async function verifyWithoutJavaScript(browser) {
  const page = await browser.newPage();
  const problems = await blockExternalRequests(page);
  await page.setJavaScriptEnabled(false);
  await page.goto(url.href, { waitUntil: "networkidle0" });
  await assertArticle(page);
  assert.deepEqual(problems, []);
  await page.close();
  console.log("All reading content is available without JavaScript");
}

async function blockExternalRequests(page) {
  const problems = [];
  page.setDefaultTimeout(6000);
  await page.setRequestInterception(true);
  page.on("request", (request) => {
    if (
      new URL(request.url()).origin === url.origin ||
      /^(data:|blob:)/.test(request.url())
    ) {
      void request.continue();
    } else {
      problems.push(`Off-origin request: ${request.url()}`);
      void request.abort();
    }
  });
  page.on("response", (response) => {
    if (response.status() >= 400)
      problems.push(`${response.status()} ${response.url()}`);
  });
  page.on("pageerror", (error) => problems.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") problems.push(message.text());
  });
  return problems;
}

async function assertArticle(page) {
  assert.deepEqual(
    await page.$$eval("main > section:not([hidden])", (nodes) =>
      nodes.map(({ id }) => id)
    ),
    sections
  );
  const { text, overflow } = await page.$eval("main", (main) => ({
    text: main.textContent,
    overflow:
      document.documentElement.scrollWidth >
      document.documentElement.clientWidth,
  }));
  assert.equal(overflow, false, "Article must fit the viewport width");
  assert.match(text, /4,500/);
  assert.match(text, /\$4\.75/);
  assert.doesNotMatch(text, /\b(TODO|placeholder|fictional)\b/i);
  assert.doesNotMatch(text, /Doc Summary|electricity bill/i);
  assert.ok(
    await page.$eval(
      "#work .talk-agent-card",
      (card) =>
        card.compareDocumentPosition(
          document.querySelector("#work .talk-tool-card")
        ) & Node.DOCUMENT_POSITION_FOLLOWING
    ),
    "Agent leads the work section"
  );
}

async function cardNames(page) {
  return page.$$eval("#compare article:not([hidden]) h3", (headings) =>
    headings.map((heading) => heading.textContent)
  );
}

async function assertPresenter(page, browser, problems) {
  const popupTarget = browser.waitForTarget(
    (target) =>
      target.url().startsWith(url.href) &&
      new URL(target.url()).searchParams.has("presenter")
  );
  await page.keyboard.press("n");
  const popup = await (await popupTarget).page();
  assert.ok(popup);
  popup.on("pageerror", (error) => problems.push(error.message));
  await page.$eval("#sovereignty", (section) => section.scrollIntoView());
  await popup.waitForFunction(() =>
    document
      .querySelector(".talk-presenter h2")
      ?.textContent.includes("Sovereignty")
  );
  await page.keyboard.press("t");
  await popup.waitForSelector(".talk-presenter output");
  await page.keyboard.press("End");
  await popup.waitForFunction(() =>
    document
      .querySelector(".talk-presenter h2")
      ?.textContent.includes("look past the leaderboard")
  );
  await popup.close();
}
