// An identity provider for one test, made with oidc-provider, which is certified by the OpenID
// Foundation. Anybody can sign in with any name. It makes out its tokens to one address only.
import { errors, Provider } from "oidc-provider";

const [issuer, address] = process.argv.slice(2);

const provider = new Provider(issuer, {
  // A provider refuses a client that asks for a scope which it does not know.
  scopes: ["openid", "offline_access", "recall", "propose"],
  features: {
    registration: { enabled: true },
    resourceIndicators: {
      enabled: true,
      getResourceServerInfo(_, asked) {
        if (asked !== address) throw new errors.InvalidTarget();
        return { scope: "recall propose", audience: address, accessTokenFormat: "jwt" };
      },
    },
  },
});
provider.on("server_error", (_, error) => console.error(error));
provider.listen(Number(new URL(issuer).port), () => console.log("ready"));
