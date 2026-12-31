/// <reference types="astro/client" />

interface ImportMetaEnv {
  /**
  True in the browser version (astro.config.mjs).
  */
  readonly SITE_APP: boolean;
}
