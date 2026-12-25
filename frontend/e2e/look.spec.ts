import { asRina as test } from "./person";
import { expectFitsEveryScreen, propose, remember } from "./stack";

// The graph is in facts.spec.ts, because it stays empty until somebody has approved a fact.
const PAGES: [string, string][] = [
  ["/?q=What+do+we+pay+with%3F", "What the agent reads"],
  ["/inbox", "It rests on"],
  ["/connect", "Create a token"],
  ["/activity", "Who asked"],
  ["/benchmark", "docs/benchmark-protocol.md"],
  ["/access", "Accounts|No program"],
  ["/source/F1", "Where it comes from"],
  ["/source/P1", "lines"],
];

test.beforeAll(async ({ request }) => {
  const evidence = "Customers pay with Stripe since the spring.";
  await remember(request, "money", { "pay.md": evidence });
  await propose(request, {
    subject: "Customers",
    relation: "pay with",
    object: "Stripe",
    evidence,
  });
});

for (const [path, words] of PAGES) {
  test(`${path} fits every screen and can be read by everybody`, ({ page }) =>
    expectFitsEveryScreen(page, path, words));
}
