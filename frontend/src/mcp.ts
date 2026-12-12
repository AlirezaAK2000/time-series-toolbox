import { App } from "@modelcontextprotocol/ext-apps";

export const app = new App({ name: "Time Series Toolbox", version: "0.1.0" }, {});

export async function call<T>(name: string, args: Record<string, unknown> = {}): Promise<T> {
  const response = await app.callServerTool({ name, arguments: args }, { timeout: 180_000 });
  const first = response.content?.find((item) => item.type === "text");
  if (response.isError) throw new Error(first?.text ?? "The server could not complete the request.");
  if (response.structuredContent) return response.structuredContent as T;
  if (first) return JSON.parse(first.text) as T;
  throw new Error("The tool returned no data.");
}

export async function sendChatContext(context: Record<string, unknown>, prompt: string): Promise<boolean> {
  try {
    await app.updateModelContext({
      content: [{ type: "text", text: prompt }], structuredContent: context,
    }, { timeout: 4500 });
  } catch {
    // The follow-up message can still carry the durable identifier.
  }
  try {
    const reply = await app.sendMessage({
      role: "user", content: [{ type: "text", text: prompt }],
    }, { timeout: 4500 });
    return !reply.isError;
  } catch {
    return false;
  }
}

export async function continueInChat(feedback: Record<string, unknown>): Promise<string> {
  const id = String(feedback.feedback_id);
  const prompt = `Read time series feedback ${id} using get_feedback and continue the analysis.`;
  return await sendChatContext(feedback, prompt)
    ? `Saved feedback ${id} and sent a follow-up to the conversation.`
    : `Feedback saved. Paste into chat: ${prompt}`;
}
