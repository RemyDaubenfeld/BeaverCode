// Onglet courant d'une page, gardé dans l'adresse (?tab=…) : il survit à un rechargement et un lien peut ouvrir
// directement le bon onglet (ex. /settings?tab=benchmark). Valeur inconnue ou absente → premier onglet.
// router.replace (pas push) : changer d'onglet n'ajoute pas d'entrée à l'historique du navigateur.
export function useTabQuery(ids) {
  const route = useRoute()
  const router = useRouter()
  return computed({
    get: () => (ids.includes(route.query.tab) ? route.query.tab : ids[0]),
    set: (tab) => router.replace({ query: { ...route.query, tab } }),
  })
}
