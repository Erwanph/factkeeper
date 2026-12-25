import { composeWith } from "../e2e/stack";

const PORTS = {
  FACTKEEPER_WEB_PORT: "3160",
  FACTKEEPER_API_PORT: "8160",
  FACTKEEPER_DB_PORT: "5560",
};
export const WEB = `http://localhost:${PORTS.FACTKEEPER_WEB_PORT}`;
export const API = `http://127.0.0.1:${PORTS.FACTKEEPER_API_PORT}`;

const compose = composeWith({
  ...PORTS,
  COMPOSE_PROJECT_NAME: "factkeeper-film",
  COMPOSE_PATH_SEPARATOR: ",",
  COMPOSE_FILE: "compose.yaml,demo/compose.yaml",
});

/** The public demo with an empty memory. What it returns runs at the end. */
export default function start() {
  compose("down", "--volumes");
  compose("up", "--build", "--wait");
  return () => compose("down", "--volumes");
}
