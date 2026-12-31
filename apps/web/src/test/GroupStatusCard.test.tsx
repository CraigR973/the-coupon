import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { GroupStatusCard } from "../components/GroupCoupon";
import type { GroupPhase } from "../lib/groupCoupon";

/** Batch 298: once the Group game locks, nobody is late any more. */
function card(phase: GroupPhase) {
  render(
    <GroupStatusCard
      phase={phase}
      clock={null}
      status={null}
      result={{ status: "pending", final: false }}
      showResult={false}
      picked={2}
      members={4}
      mine={null}
      canSwitch={false}
      noPick="No pick"
      stillToPick={["Alice", "Carol"]}
    />,
  );
  return screen.getByTestId("group-still-to-pick");
}

describe("Batch 298: the Group card's missing members", () => {
  it("says who it is waiting on while the game is open", () => {
    expect(card("open")).toHaveTextContent("Waiting on Alice, Carol");
  });

  it.each(["locked_incomplete", "locked", "settled"] as const)(
    "says who didn't pick once the game is %s",
    (phase) => {
      const line = card(phase);
      expect(line).toHaveTextContent("Didn't pick: Alice, Carol");
      expect(line).not.toHaveTextContent(/waiting/i);
    },
  );
});
