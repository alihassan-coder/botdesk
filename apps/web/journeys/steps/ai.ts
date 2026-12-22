import { randomUUID } from "node:crypto";
import type { Account, Cue } from "../stand-in-ai/script";
import { STAND_IN_AI_URL } from "../addresses";

/**
 * A person's account at the stand-in AI company: a key and an address to paste into BotDesk, and
 * (behind the scenes) what the company's model will say to them.
 */
export class AiAccount {
  readonly baseUrl = `${STAND_IN_AI_URL}/v1`;
  readonly key = `test-journey-${randomUUID().slice(0, 8)}-not-real-1234`;
  private account: Account = { script: [] };

  static async open(): Promise<AiAccount> {
    const account = new AiAccount();
    await account.save();
    return account;
  }

  /** What bots answer from now on: the first cue that fits what the bot was just told. */
  async willAnswer(...script: Cue[]) {
    this.account.script = script;
    await this.save();
  }

  /** From now on the company turns the key away. */
  async startsRefusing(reason: NonNullable<Account["refused"]>) {
    this.account.refused = reason;
    await this.save();
  }

  async acceptsAgain() {
    delete this.account.refused;
    await this.save();
  }

  /** Lets an answer that stopped half way (`first`) go on. */
  async carryOn() {
    await this.call("POST", "/carry-on");
  }

  private save() {
    return this.call("PUT", "", this.account);
  }

  private async call(method: string, action: string, body?: unknown) {
    const url = `${STAND_IN_AI_URL}/stand-in/accounts/${this.key}${action}`;
    const answer = await fetch(url, { method, body: body === undefined ? undefined : JSON.stringify(body) });
    if (!answer.ok) throw new Error(`The stand-in AI said ${answer.status} to ${method} ${url}`);
  }
}
