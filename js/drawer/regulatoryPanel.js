/**
 * Regulatory Panel - Regulatory/Compliance section of the Commercial Drawer
 * Contains: Permits, Compliance, Environmental, Building Codes, Risk Assessment
 */

class RegulatoryPanel {
  constructor(app) {
    this.app = app;
  }

  render(b) {
    if (!b) return '';

    const contact = b.contact || {};
    const parcel = contact.parcel || {};
    const propClass = parcel.propClass || '';
    const yrBuilt = parcel.yrBuilt || null;
    const units = Array.isArray(b.preAuditRTUs) ? b.preAuditRTUs : [];
    const r22Units = units.filter(u => (u.refrigerant || '').includes('R-22')).length;
    const criticalUnits = units.filter(u => (u.conditionTier || '').includes('Tier 4') || u.replacementUrgency === 'Inmediata').length;

    // Determine regulatory flags
    const flags = [];
    if (r22Units > 0) flags.push({ level: 'high', text: `${r22Units} unidad(es) con R-22 (Fase out EPA 2020)` });
    if (criticalUnits > 0) flags.push({ level: 'high', text: `${criticalUnits} unidad(es) críticas - reemplazo inmediato` });
    if (yrBuilt && yrBuilt < 1980) flags.push({ level: 'medium', text: `Edificio anterior a 1980 - posible amianto/PCB` });
    if (propClass === '4B') flags.push({ level: 'medium', text: 'Clase Industrial - permisos ambientales adicionales' });
    if (propClass === '15A' || propClass === '15C') flags.push({ level: 'low', text: 'Propiedad exenta pública - procesos de licitación' });

    return `
      <!-- Sección Regulatoria / Cumplimiento -->
      <div id="drawerSectionRegulatory" class="drawer-section">
        <div class="section-title">
          <span>Cumplimiento Normativo & Riesgo</span>
          <span class="text-[11px] text-slate-400">NJ / EPA / OSHA</span>
        </div>

        <!-- Alertas Regulatorias -->
        <div class="space-y-2 mb-4">
          ${flags.length > 0 ? flags.map(f => `
            <div class="p-3 rounded-lg border ${f.level === 'high' ? 'bg-red-950/40 border-red-600/40' : f.level === 'medium' ? 'bg-amber-950/40 border-amber-600/40' : 'bg-sky-950/40 border-sky-600/40'}">
              <div class="flex items-center gap-2">
                <span class="text-lg">${f.level === 'high' ? '🔴' : f.level === 'medium' ? '🟡' : '🔵'}</span>
                <span class="text-sm text-white font-medium">${f.text}</span>
              </div>
            </div>
          `).join('') : `
            <div class="p-3 bg-emerald-950/30 border border-emerald-600/40 rounded-lg">
              <div class="flex items-center gap-2">
                <span class="text-lg">🟢</span>
                <span class="text-sm text-emerald-300">Sin alertas regulatorias críticas detectadas</span>
              </div>
            </div>
          `}
        </div>

        <!-- Permisos y Licencias -->
        <div class="bg-slate-900/50 border border-slate-700/50 rounded-lg p-3 mb-4">
          <h4 class="text-xs font-semibold text-slate-400 uppercase tracking-wider mb-3">Permisos y Licencias Requeridos</h4>
          <div class="space-y-2 text-[11px]">
            <div class="flex items-center gap-2 p-2 bg-slate-800/50 rounded">
              <span class="text-lg">📋</span>
              <div>
                <div class="font-medium text-white">Permiso HVAC (NJ DCA)</div>
                <div class="text-slate-400">Requerido para reemplazo de equipos > 5 Tn</div>
              </div>
              <span class="ml-auto text-[10px] px-2 py-0.5 rounded bg-emerald-950/50 text-emerald-300 border border-emerald-600/40">Estándar</span>
            </div>
            ${r22Units > 0 ? `
            <div class="flex items-center gap-2 p-2 bg-slate-800/50 rounded">
              <span class="text-lg">☢️</span>
              <div>
                <div class="font-medium text-white">Manejo de Refrigerante R-22</div>
                <div class="text-slate-400">Certificación EPA 608 Tipo II/Universal requerida</div>
              </div>
              <span class="ml-auto text-[10px] px-2 py-0.5 rounded bg-red-950/50 text-red-300 border border-red-600/40">Crítico</span>
            </div>
            ` : ''}
            <div class="flex items-center gap-2 p-2 bg-slate-800/50 rounded">
              <span class="text-lg">🏗️</span>
              <div>
                <div class="font-medium text-white">Permiso Construcción (Municipal)</div>
                <div class="text-slate-400">Si modificación estructural en techo > 100 sqft</div>
              </div>
              <span class="ml-auto text-[10px] px-2 py-0.5 rounded bg-sky-950/50 text-sky-300 border border-sky-600/40">Condicional</span>
            </div>
            <div class="flex items-center gap-2 p-2 bg-slate-800/50 rounded">
              <span class="text-lg">⚡</span>
              <div>
                <div class="font-medium text-white">Eléctrico (NJ CEC)</div>
                <div class="text-slate-400">Nuevo circuito / upgrade panel para equipos mayores</div>
              </div>
              <span class="ml-auto text-[10px] px-2 py-0.5 rounded bg-sky-950/50 text-sky-300 border border-sky-600/40">Común</span>
            </div>
            ${propClass === '4B' ? `
            <div class="flex items-center gap-2 p-2 bg-slate-800/50 rounded">
              <span class="text-lg">🏭</span>
              <div>
                <div class="font-medium text-white">Permiso Aire (NJDEP)</div>
                <div class="text-slate-400">Fuente estacionaria - posible Title V / Permiso General</div>
              </div>
              <span class="ml-auto text-[10px] px-2 py-0.5 rounded bg-amber-950/50 text-amber-300 border border-amber-600/40">Revisar</span>
            </div>
            ` : ''}
          </div>
        </div>

        <!-- Códigos y Estándares Aplicables -->
        <div class="bg-slate-900/50 border border-slate-700/50 rounded-lg p-3 mb-4">
          <h4 class="text-xs font-semibold text-slate-400 uppercase tracking-wider mb-3">Códigos y Estándares Aplicables</h4>
          <div class="grid grid-cols-2 gap-2 text-[11px]">
            <div class="bg-slate-800/50 p-2 rounded">
              <div class="font-medium text-cyan-300">IMC 2021 (NJ Ed.)</div>
              <div class="text-slate-400">International Mechanical Code</div>
            </div>
            <div class="bg-slate-800/50 p-2 rounded">
              <div class="font-medium text-cyan-300">NEC 2020 (NJ Ed.)</div>
              <div class="text-slate-400">National Electrical Code</div>
            </div>
            <div class="bg-slate-800/50 p-2 rounded">
              <div class="font-medium text-cyan-300">ASHRAE 90.1-2019</div>
              <div class="text-slate-400">Eficiencia energética edificios</div>
            </div>
            <div class="bg-slate-800/50 p-2 rounded">
              <div class="font-medium text-cyan-300">EPA 608</div>
              <div class="text-slate-400">Certificación manejo refrigerantes</div>
            </div>
            <div class="bg-slate-800/50 p-2 rounded">
              <div class="font-medium text-cyan-300">OSHA 1910.269</div>
              <div class="text-slate-400">Seguridad trabajo en altura/eléctrico</div>
            </div>
            <div class="bg-slate-800/50 p-2 rounded">
              <div class="font-medium text-cyan-300">NJ UCC 5:23</div>
              <div class="text-slate-400">Uniform Construction Code NJ</div>
            </div>
          </div>
        </div>

        <!-- Evaluación de Riesgo -->
        <div class="bg-slate-900/50 border border-slate-700/50 rounded-lg p-3 mb-4">
          <h4 class="text-xs font-semibold text-slate-400 uppercase tracking-wider mb-3">Evaluación de Riesgo Comercial</h4>
          <div class="grid grid-cols-3 gap-2 text-[11px]">
            <div class="bg-slate-800/50 p-2 rounded text-center">
              <div class="font-bold text-${r22Units > 0 || criticalUnits > 0 ? 'red' : 'emerald'}-300 text-lg">${r22Units + criticalUnits > 0 ? 'ALTO' : 'BAJO'}</div>
              <div class="text-slate-400">Riesgo Técnico</div>
            </div>
            <div class="bg-slate-800/50 p-2 rounded text-center">
              <div class="font-bold text-${propClass === '4B' || propClass === '15A' ? 'amber' : 'emerald'}-300 text-lg">${propClass === '4B' || propClass === '15A' ? 'MEDIO' : 'BAJO'}</div>
              <div class="text-slate-400">Riesgo Regulatorio</div>
            </div>
            <div class="bg-slate-800/50 p-2 rounded text-center">
              <div class="font-bold text-cyan-300 text-lg">${contact.ownerName && contact.phone ? 'BAJO' : 'MEDIO'}</div>
              <div class="text-slate-400">Riesgo Acceso</div>
            </div>
          </div>
          <div class="mt-2 text-[10px] text-slate-400">
            <strong>Recomendación:</strong> 
            ${r22Units > 0 ? 'Priorizar reemplazo R-22 por cumplimiento EPA. ' : ''}
            ${criticalUnits > 0 ? 'Planificar reemplazo inmediato unidades críticas. ' : ''}
            ${!contact.ownerName || !contact.phone ? 'Completar inteligencia de contacto antes de acercamiento. ' : 'Contacto identificado - proceder con outreach.'}
          </div>
        </div>

        <!-- Historial y Documentación -->
        <div class="bg-slate-900/50 border border-slate-700/50 rounded-lg p-3">
          <h4 class="text-xs font-semibold text-slate-400 uppercase tracking-wider mb-3">Documentación Sugerida para Prospectación</h4>
          <div class="space-y-1 text-[10px] text-slate-300">
            <div class="flex items-center gap-2"><input type="checkbox" class="w-4 h-4 accent-cyan-500"> Carta de presentación + Capability Statement</div>
            <div class="flex items-center gap-2"><input type="checkbox" class="w-4 h-4 accent-cyan-500"> Hoja de especificaciones equipos detectados (N0/N1)</div>
            <div class="flex items-center gap-2"><input type="checkbox" class="w-4 h-4 accent-cyan-500"> Estimación presupuesto reemplazo + PM 10 años</div>
            <div class="flex items-center gap-2"><input type="checkbox" class="w-4 h-4 accent-cyan-500"> Referencias proyectos similares en Somerset/NJ</div>
            <div class="flex items-center gap-2"><input type="checkbox" class="w-4 h-4 accent-cyan-500"> Certificaciones EPA 608 / NATE / Licencias NJ</div>
            <div class="flex items-center gap-2"><input type="checkbox" class="w-4 h-4 accent-cyan-500"> Seguro responsabilidad civil / Workers Comp</div>
            <div class="flex items-center gap-2"><input type="checkbox" class="w-4 h-4 accent-cyan-500"> Plan de seguridad trabajo en altura (OSHA)</div>
            ${r22Units > 0 ? `<div class="flex items-center gap-2"><input type="checkbox" class="w-4 h-4 accent-red-500"> Plan manejo recuperación R-22 (EPA 608)</div>` : ''}
          </div>
        </div>
      </div>
    `;
  }
}

// Export for module system
if (typeof module !== 'undefined' && module.exports) {
  module.exports = RegulatoryPanel;
} else {
  window.RegulatoryPanel = RegulatoryPanel;
}