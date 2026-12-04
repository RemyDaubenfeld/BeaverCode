import { pauseBenchmark } from '../../services/benchmark.service';

// Met en pause le run en cours : les tests restants sont notés (.data/paused-run.json), puis le script est
// arrêté. Le test en cours est perdu et sera repassé à la reprise.
export default defineEventHandler(async () => {
  const paused = await pauseBenchmark();
  if (!paused) {
    throw createError({
      statusCode: 409,
      statusMessage: 'Ce run n\'est pas suivi par le serveur (lancé avant un redémarrage de la WebUI) : il ne peut qu\'être arrêté',
    });
  }
  return paused;
});
