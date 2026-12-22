import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { SecondOpinion } from "./second-opinion";

describe("SecondOpinion", () => {
  it("says what looks wrong and who found it", () => {
    render(<SecondOpinion opinion={{ checker: "GPT", sentence: "you asked for Thursday, but the email says Friday" }} />);
    expect(screen.getByText("Second opinion from GPT:").parentElement).toHaveTextContent(
      "Second opinion from GPT: you asked for Thursday, but the email says Friday.",
    );
  });

  it("shows nothing at all without a finding", () => {
    const { container } = render(<SecondOpinion opinion={undefined} />);
    expect(container).toHaveTextContent("");
  });
});
