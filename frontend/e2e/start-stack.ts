import { compose } from "./stack";

/** Runs once before all tests. What it returns runs once after them. */
export default function start() {
  compose("down", "--volumes");
  compose("up", "--build", "--wait");
  return () => compose("down", "--volumes");
}
