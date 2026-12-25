import { fireEvent, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { FilePart as FilePartData } from "@/data/types";
import { renderUI } from "@/test/render";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { MadeFilePart } from "./made-file-part";

const XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
const workbook: FilePartData = { type: "file", fileId: "f1", botId: "b1", path: "reports/q4-sales.xlsx", contentType: XLSX, sizeBytes: 8_400 };
const chart: FilePartData = { type: "file", fileId: "f2", path: "chart.png", contentType: "image/png", sizeBytes: 52_000 };

describe("MadeFilePart", () => {
  withFakeApi();

  it("says what the file is, and offers it as a download and in Files", async () => {
    await signInOnApi();
    renderUI(<MadeFilePart part={workbook} />);
    expect(screen.getByText("q4-sales.xlsx")).toBeInTheDocument();
    expect(screen.getByText("Excel workbook · 8 KB")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "q4-sales.xlsx" })).toHaveAttribute("href", "http://api.test/api/v1/orgs/o1/files/f1/content");
    expect(screen.getByRole("link", { name: "Download q4-sales.xlsx" })).toHaveAttribute("href", "http://api.test/api/v1/orgs/o1/files/f1/content?download=true");
    expect(screen.getByRole("link", { name: "Open q4-sales.xlsx in Files" })).toHaveAttribute("href", "/files?folder=b1");
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
  });

  it("shows a picture large, and its icon when the picture is gone", async () => {
    await signInOnApi();
    renderUI(<MadeFilePart part={chart} />);
    const picture = screen.getByRole("img", { name: "chart.png" });
    expect(screen.getByRole("link", { name: "Open chart.png in Files" })).toHaveAttribute("href", "/files");
    fireEvent.error(picture);
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
    expect(screen.getByText(/^Picture · /)).toBeInTheDocument();
  });
});
