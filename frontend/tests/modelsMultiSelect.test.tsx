import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ModelsPage } from "../src/pages/ModelsPage";
import { api } from "../src/api/client";
import type { ModelsStatus } from "../src/types/api";

vi.mock("../src/api/client", () => ({
  api: {
    getModels: vi.fn(),
    selectModel: vi.fn(),
    testOllamaConnection: vi.fn(),
    testModelInference: vi.fn(),
  },
}));

const MULTI_MODEL_STATUS: ModelsStatus = {
  ollama_connected: true,
  ollama_base_url: "http://127.0.0.1:11434",
  active_model: "qwen2.5:7b-instruct",
  error: null,
  models: [
    {
      name: "qwen2.5:7b-instruct",
      provider: "ollama",
      family: "qwen2",
      parameter_size: "7.6B",
      quantization: "Q4_K_M",
      size_bytes: 4_683_087_332,
      is_available: true,
      is_default: true,
      num_ctx: 16384,
      last_verified_at: "2026-12-24T15:00:00Z",
      metadata_json: {},
    },
    {
      name: "qwen3.5:9b",
      provider: "ollama",
      family: "qwen3",
      parameter_size: "9B",
      quantization: "Q4_K_M",
      size_bytes: 5_500_000_000,
      is_available: true,
      is_default: false,
      num_ctx: 16384,
      last_verified_at: "2026-12-24T15:00:00Z",
      metadata_json: {},
    },
    {
      name: "ornith:latest",
      provider: "ollama",
      family: "qwen3",
      parameter_size: "9B",
      quantization: "Q4_K_M",
      size_bytes: 5_400_000_000,
      is_available: true,
      is_default: false,
      num_ctx: 16384,
      last_verified_at: "2026-12-24T15:00:00Z",
      metadata_json: {},
    },
  ],
  running_models: [
    {
      name: "qwen3.5:9b",
      model: "qwen3.5:9b",
      size_bytes: 5_500_000_000,
      size_vram_bytes: 5_200_000_000,
      context_length: 16384,
      parameter_size: "9B",
      quantization: "Q4_K_M",
      expires_at: null,
    },
  ],
};

describe("ModelsPage multi-model integration", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.getModels).mockResolvedValue(MULTI_MODEL_STATUS);
    vi.mocked(api.selectModel).mockResolvedValue({
      ...MULTI_MODEL_STATUS,
      active_model: "ornith:latest",
      models: MULTI_MODEL_STATUS.models.map((m) => ({
        ...m,
        is_default: m.name === "ornith:latest",
      })),
    });
    vi.mocked(api.testModelInference).mockResolvedValue({
      success: true,
      model_name: "qwen3.5:9b",
      response_text: "Operational.",
      latency_ms: 1200,
      error: null,
    });
  });

  it("renders all discovered models with DEFAULT and LOADED tags", async () => {
    render(<ModelsPage />);
    await waitFor(() => {
      expect(screen.getAllByText("qwen2.5:7b-instruct").length).toBeGreaterThan(0);
    });
    expect(screen.getAllByText("qwen3.5:9b").length).toBeGreaterThan(0);
    expect(screen.getAllByText("ornith:latest").length).toBeGreaterThan(0);
    expect(screen.getByText("DEFAULT")).toBeInTheDocument();
    expect(screen.getByText("LOADED")).toBeInTheDocument();
  });

  it("tests inference against a selected non-default model", async () => {
    render(<ModelsPage />);
    // Wait by text instead of polling getAllByRole across the full Ant Design table DOM.
    const matches = await screen.findAllByText("qwen3.5:9b");
    const row = matches.map((el) => el.closest("tr")).find((tr) => tr !== null) ?? null;
    expect(row).not.toBeNull();
    const testBtn = Array.from(row!.querySelectorAll("button")).find((b) =>
      /test/i.test(b.textContent || "")
    );
    expect(testBtn).toBeDefined();
    fireEvent.click(testBtn!);

    await waitFor(() => {
      expect(api.testModelInference).toHaveBeenCalledWith(
        expect.objectContaining({ model_name: "qwen3.5:9b" })
      );
    });
    // Wait for async inference state updates (result card & loading flag) to settle cleanly.
    await screen.findByText(/Operational\./);
  }, 10_000);

  it("allows setting a non-default model as default", async () => {
    render(<ModelsPage />);
    const matches = await screen.findAllByText("ornith:latest");
    const row = matches.map((el) => el.closest("tr")).find((tr) => tr !== null) ?? null;
    expect(row).not.toBeNull();
    const setDefaultBtn = Array.from(row!.querySelectorAll("button")).find((b) =>
      /set default/i.test(b.textContent || "")
    );
    expect(setDefaultBtn).toBeDefined();
    fireEvent.click(setDefaultBtn!);

    await waitFor(() => {
      expect(api.selectModel).toHaveBeenCalledWith("ornith:latest");
    });
  }, 10_000);
});
