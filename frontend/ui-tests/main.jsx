import { runAll } from './harness.jsx';
import { register as registerViews } from './views.test.jsx';
import { register as registerAlerts } from './alerts.test.jsx';
import { register as registerBar } from './bar.test.jsx';
import { register as registerConnection } from './connection.test.jsx';
import { register as registerTierLanding } from './tierlanding.test.jsx';
import { register as registerSeo } from './seo.test.jsx';
import { register as registerInstagram } from './instagram.test.jsx';
import { register as registerTierCards } from './tiercards.test.jsx';
import { register as registerIrrigation } from './irrigation.test.jsx';
import { register as registerFieldCheck } from './fieldcheck.test.jsx';
import { register as registerMapLegend } from './maplegend.test.jsx';
import { register as registerPathway } from './pathway.test.jsx';
import { register as registerAssessment } from './assessment.test.jsx';
import { register as registerSpectra } from './spectra.test.jsx';
import { register as registerView3d } from './view3d.test.jsx';
import { register as registerWorld3d } from './view3d-world.test.jsx';
import { register as registerImageLab } from './imagelab.test.jsx';
export async function main() { registerViews(); registerAlerts(); registerBar(); registerConnection(); registerTierLanding(); registerSeo(); registerInstagram(); registerTierCards(); registerIrrigation(); registerFieldCheck(); registerMapLegend(); registerPathway(); registerAssessment(); registerSpectra(); registerView3d(); registerWorld3d(); registerImageLab(); return runAll(); }
