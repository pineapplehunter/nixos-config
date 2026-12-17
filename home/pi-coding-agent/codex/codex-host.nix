{ pkgs, codexImages }:
let
  piRoot = "${pkgs.pi-coding-agent}/lib/node_modules/pi-monorepo";
  broker = pkgs.replaceVars ./codex_host.mts {
    PI_RUNTIME = "${piRoot}/dist/index.js";
    PI_AI_RETRY = "${piRoot}/node_modules/@earendil-works/pi-ai/dist/utils/retry.js";
  };
  ws = pkgs.replaceVars ./codex_chat_ws.mts {
    PI_TRANSCRIPT = "${piRoot}/node_modules/@earendil-works/pi-ai/dist/utils/transcript.js";
    PI_CODEX_API = "${piRoot}/node_modules/@earendil-works/pi-ai/dist/api/openai-codex-responses.js";
  };
  chatTest = pkgs.replaceVars ./codex_chat.test.mjs {
    PI_CODEX_API = "${piRoot}/node_modules/@earendil-works/pi-ai/dist/api/openai-codex-responses.js";
  };
  image = pkgs.replaceVars ./codex_image_host.mts {
    IMAGE_PACKAGE = codexImages;
  };
  tsconfig = pkgs.replaceVars ./codex-tsconfig.json {
    PI_ROOT = piRoot;
  };
in
pkgs.runCommand "pi-codex-host" {
  nativeBuildInputs = [
    pkgs.nodejs
    pkgs.typescript
  ];
} ''
  cp ${broker} codex_host.mts
  cp ${ws} codex_chat_ws.mts
  cp ${image} codex_image_host.mts
  cp ${./codex_search.mts} codex_search.mts
  cp ${./codex_protocol.mts} codex_protocol.mts
  cp ${tsconfig} tsconfig.json
  tsc --project tsconfig.json --pretty false
  for file in ./*.mts; do
    # Check that Node can load this syntax without transforming TypeScript.
    node --check "$file"
  done
  cp ${chatTest} codex_chat.test.mjs
  cp ${./codex_search.test.mjs} codex_search.test.mjs
  node --test codex_chat.test.mjs codex_search.test.mjs
  install -Dm644 -t "$out" ./*.mts
''
