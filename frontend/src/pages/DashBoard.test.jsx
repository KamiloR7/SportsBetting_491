import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  getLeagues: vi.fn(),
  getMatches: vi.fn(),
  getTeams: vi.fn(),
}));

vi.mock("../services/matches", () => mocks);
vi.mock("../components/FixtureRefreshStatus", () => ({ default: () => null }));
vi.mock("../components/MatchCard", () => ({ default: () => null }));
vi.mock("../components/ModelInsights", () => ({ default: () => null }));
vi.mock("../components/DemoNotice", () => ({ default: () => null }));

import Dashboard from "./DashBoard";

const teams = [{ id: 42, name: "Cincinnati Bengals", sport: { slug: "football" } }];

function renderDashboard(path = "/dashboard?league=football&status=scheduled") {
  return render(<MemoryRouter initialEntries={[path]}><Dashboard /></MemoryRouter>);
}

describe("SCRUM-328 dashboard team-filter recovery", () => {
  beforeEach(() => {
    mocks.getLeagues.mockResolvedValue([{ id: 1, abbreviation: "NFL" }]);
    mocks.getMatches.mockResolvedValue([]);
    mocks.getTeams.mockReset();
  });

  it("shows loading feedback until teams arrive, then enables the filter", async () => {
    let finishRequest;
    mocks.getTeams.mockReturnValue(new Promise((resolve) => { finishRequest = resolve; }));
    renderDashboard();

    expect(screen.getByText("Loading team filters…")).toBeVisible();
    expect(screen.getByLabelText("Team")).toBeDisabled();

    finishRequest(teams);

    expect(await screen.findByRole("option", { name: "Cincinnati Bengals" })).toBeVisible();
    expect(screen.getByLabelText("Team")).toBeEnabled();
  });

  it("cancels the team lookup when the dashboard unmounts", () => {
    mocks.getTeams.mockReturnValue(new Promise(() => {}));
    const { unmount } = renderDashboard();
    const [{ signal }] = mocks.getTeams.mock.calls[0];

    expect(signal).toBeInstanceOf(AbortSignal);
    expect(signal.aborted).toBe(false);

    unmount();

    expect(signal.aborted).toBe(true);
  });

  it("explains a failed lookup and retries without disabling other match filters", async () => {
    mocks.getTeams
      .mockRejectedValueOnce(new Error("Backend unavailable"))
      .mockResolvedValueOnce(teams);
    renderDashboard("/dashboard?league=football&status=scheduled&team_id=42");

    expect(await screen.findByRole("alert")).toHaveTextContent("Team filters are temporarily unavailable.");
    expect(screen.getByRole("alert")).toHaveTextContent("Backend unavailable");
    expect(screen.getByLabelText("Team")).toBeDisabled();
    expect(screen.getByLabelText("Team")).toHaveValue("42");
    expect(screen.getByLabelText("Match status")).toBeEnabled();
    expect(screen.getByLabelText("Date")).toBeEnabled();

    await userEvent.click(screen.getByRole("button", { name: "Retry team filters" }));

    expect(await screen.findByRole("option", { name: "Cincinnati Bengals" })).toBeVisible();
    await waitFor(() => expect(screen.getByLabelText("Team")).toBeEnabled());
    expect(mocks.getTeams).toHaveBeenCalledTimes(2);
    expect(mocks.getMatches).toHaveBeenCalledWith(1, expect.objectContaining({ teamId: "42" }));
  });

  it("rejects malformed team records and lets the user retry", async () => {
    mocks.getTeams
      .mockResolvedValueOnce([null])
      .mockResolvedValueOnce(teams);
    renderDashboard();

    expect(await screen.findByRole("alert")).toHaveTextContent("Team filters are temporarily unavailable.");
    expect(screen.getByRole("alert")).toHaveTextContent("The team list response was invalid.");
    expect(screen.getByLabelText("Team")).toBeDisabled();

    await userEvent.click(screen.getByRole("button", { name: "Retry team filters" }));

    expect(await screen.findByRole("option", { name: "Cincinnati Bengals" })).toBeVisible();
    await waitFor(() => expect(screen.getByLabelText("Team")).toBeEnabled());
    expect(mocks.getTeams).toHaveBeenCalledTimes(2);
  });

  it("rejects duplicate team IDs and recovers on retry", async () => {
    mocks.getTeams
      .mockResolvedValueOnce([
        teams[0],
        { id: teams[0].id, name: "Duplicate team", sport: { slug: "football" } },
      ])
      .mockResolvedValueOnce(teams);
    renderDashboard();

    expect(await screen.findByRole("alert")).toHaveTextContent("The team list response contained duplicate IDs.");
    expect(screen.getByLabelText("Team")).toBeDisabled();

    await userEvent.click(screen.getByRole("button", { name: "Retry team filters" }));

    expect(await screen.findByRole("option", { name: "Cincinnati Bengals" })).toBeVisible();
    await waitFor(() => expect(screen.getByLabelText("Team")).toBeEnabled());
    expect(mocks.getTeams).toHaveBeenCalledTimes(2);
  });
});
