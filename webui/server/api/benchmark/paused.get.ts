import { getPausedRun } from '../../services/benchmark.service';

// Run en pause à reprendre (null s'il n'y en a pas)
export default defineEventHandler(() => getPausedRun());
