import { json } from "@remix-run/node";
import snapshot from "~/components/BeyondAccuracyTalk/model-picker-options.json";

// The talk's offline stand-in for the server's "/__/llm-models/picker/".
export async function action() {
  return json(snapshot.options);
}
