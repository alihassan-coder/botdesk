// @vitest-environment node
import { describe, expect, it } from "vitest";
import { mailboxAddress, takeLetter, type SlackLetter } from "./slack-mailbox";

const secret = "test-server-secret-not-real-1234";
const orgId = "0f8fad5b-d9cb-469f-a165-70867728950e";
const address = "0f8fad5bd9cb469fa16570867728950e.a6afca9b362b5af7c9d94be00e3b3be7";
const signed = { "x-slack-signature": "v0=abc", "x-slack-request-timestamp": "1798272000" };

function call(body: BodyInit, headers: Record<string, string> = signed) {
  return new Request("https://botdesk.example/slack/letters", { method: "POST", body, headers });
}

function queue() {
  const letters: SlackLetter[] = [];
  return { letters, secrets: ["a newer one", secret], put: async (letter: SlackLetter) => void letters.push(letter) };
}

describe("Slack's calls for a server that sleeps", () => {
  it("makes the address that the API checks", () => {
    // The same example stands in apps/api/tests/channels/test_slack_mailbox.py.
    expect(mailboxAddress(secret, orgId)).toBe(address);
  });

  it("keeps a call exactly as it came, with its signature and when it arrived", async () => {
    const box = queue();
    const body = new Uint8Array([0xef, 0xbb, 0xbf, ...new TextEncoder().encode('{"text":"schön"}'), 0xff]);
    const answer = await takeLetter(call(body), address, box);
    expect(answer.status).toBe(200);
    const [letter] = box.letters;
    expect(new Uint8Array(Buffer.from(letter.body, "base64"))).toEqual(body);
    expect(letter).toMatchObject({ address, signature: "v0=abc", signedAt: "1798272000" });
    expect(Math.abs(letter.arrivedAt - Date.now() / 1000)).toBeLessThan(5);
  });

  it("answers Slack's question whether the address works, and keeps nothing of it", async () => {
    const box = queue();
    const answer = await takeLetter(call(JSON.stringify({ type: "url_verification", challenge: "3eZbrw1aB" })), address, box);
    expect(await answer.text()).toBe("3eZbrw1aB");
    expect(box.letters).toEqual([]);
  });

  it("takes nothing at an address we didn't make, without a signature, or over 1 MB", async () => {
    const box = queue();
    const other = `${address.slice(0, -1)}0`;
    for (const wrong of [other, "", "nothing", `${address}0`, address.split(".")[0]]) {
      expect((await takeLetter(call("{}"), wrong, box)).status).toBe(404);
    }
    expect((await takeLetter(call("{}", {}), address, box)).status).toBe(400);
    expect((await takeLetter(call(new Uint8Array(1024 * 1024 + 1)), address, box)).status).toBe(413);
    expect(box.letters).toEqual([]);
  });

  it("doesn't say it got a call that the queue didn't take", async () => {
    const put = () => Promise.reject(new Error("full"));
    expect((await takeLetter(call("{}"), address, { secrets: [secret], put })).status).toBe(503);
  });
});
