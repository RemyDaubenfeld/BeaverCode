import { clearPausedRun } from '../../services/benchmark.service';

// Abandonne le run en pause : les tests déjà passés restent au comparatif, les autres ne seront pas lancés
export default defineEventHandler(() => {
  clearPausedRun();
  return { ok: true };
});
