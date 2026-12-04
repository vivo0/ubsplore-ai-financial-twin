import type { BranchNode } from "../connector/engine";

// The same plan that was submitted to /compare for this branch.
export function statePlan(node: BranchNode) {
  return { id: node.id, name: node.label, actions: node.actions, overrides: node.overrides, goals: node.goals, constraints: node.limits };
}
