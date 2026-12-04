/**
 * Commercial Panel - Commercial/Prospecting section of the Commercial Drawer
 * Contains: Contact Info, Owner/Tenant Details, Decision Makers, Verification Status, Field Confidence
 */

class CommercialPanel {
  constructor(app) {
    this.app = app;
  }

  render(b) {
    if (!b) return '';

    const contact = b.contact || {};
    const cvf = contact.contactVerification;
    const hasLocalRealContact = Boolean(
      contact && (
        (contact.phone && !String(contact.phone).includes('No listado') && !String(contact.phone).includes('Pendiente') && !String(contact.phone).includes('Consultar'))
        || (contact.email && String(contact.email).includes('@') && !String(contact.email).includes('audit-prospect'))
        || (contact.propertyManager && !String(contact.propertyManager).includes('Administrador de Planta'))
      )
    );
    const effectiveBadge = (cvf && !(cvf.tier === 'unverified' && hasLocalRealContact))
      ? cvf.badgeLabel
      : (hasLocalRealContact
          ? ((contact && contact.parcel && contact.parcel.pamsPin) ? '🟡 Catastro NJ + Base Local' : '🟡 Base Local (Verificar)')
          : '⚪ Sin datos de contacto');
    const verifBadge = (cvf || hasLocalRealContact)
      ? `<span class="text-[9.5px] px-1.5 py-0.5 rounded border font-semibold ${
          (cvf && cvf.tier === 'verified')
            ? 'bg-emerald-950/50 text-emerald-300 border-emerald-600/40'
            : ((cvf && cvf.needsHumanReview) ? 'bg-amber-950/55 text-amber-200 border-amber-500/40' : 'bg-sky-950/45 text-sky-300 border-sky-700/40')
        }" title="${cvf ? `Puntuación verificación: ${cvf.scorePct || 0}/100` : 'Registro local'}">${effectiveBadge}</span>`
      : '';
    const contactStatusBadge = b._isLookingUpContact
      ? `<span class="text-cyan-300 text-[10px]">⏳ Buscando en línea...</span>`
      : `<div class="flex items-center gap-1 flex-wrap">${verifBadge}</div>`;

    const fieldProv = contact.fieldProvenance || {};
    const getConfidence = (field) => fieldProv[field]?.fieldConfidence ?? 0;
    const getStatus = (field) => fieldProv[field]?.status ?? 'not_found';
    const getSource = (field) => fieldProv[field]?.source ?? '';

    return `
      <!-- Sección Comercial / Prospectación -->
      <div id="drawerSectionContact" class="drawer-section">
        <div class="section-title">
          <span>Inteligencia Comercial & Contactos</span>
          ${contactStatusBadge}
        </div>

        <!-- Verificación de Contacto -->
        ${cvf ? `
        <div class="mb-3 p-3 bg-slate-900/50 border border-slate-700/50 rounded-lg">
          <div class="flex items-center justify-between mb-2">
            <span class="font-semibold text-white">Verificación de Contacto</span>
            <span class="text-[10px] text-slate-400">${cvf.tier || 'unverified'}</span>
          </div>
          <div class="grid grid-cols-3 gap-2 text-[11px]">
            <div class="bg-slate-800/50 p-2 rounded">
              <div class="text-slate-400">Score</div>
              <div class="font-bold text-cyan-300">${cvf.scorePct || 0}/100</div>
            </div>
            <div class="bg-slate-800/50 p-2 rounded">
              <div class="text-slate-400">Evidencia</div>
              <div class="font-bold text-emerald-300">${cvf.evidenceCount || 0} fuentes</div>
            </div>
            <div class="bg-slate-800/50 p-2 rounded">
              <div class="text-slate-400">Estado</div>
              <div class="font-bold ${cvf.needsHumanReview ? 'text-amber-300' : 'text-emerald-300'}">${cvf.needsHumanReview ? 'Revisión Humana' : 'OK'}</div>
            </div>
          </div>
          ${cvf.flags && cvf.flags.length > 0 ? `
            <div class="mt-2 text-[10px] text-amber-300 space-y-0.5">
              ${cvf.flags.map(f => `⚠️ ${f}`).join('<br>')}
            </div>
          ` : ''}
        </div>
        ` : ''}

        <!-- Propietario / Inquilino Principal -->
        <div class="space-y-3">
          <div class="bg-slate-900/50 border border-slate-700/50 rounded-lg p-3">
            <div class="flex items-center gap-2 mb-2">
              <span class="text-lg">🏢</span>
              <span class="font-semibold text-white">Propietario / Landlord</span>
              <span class="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-400 border border-slate-700">
                Conf: ${getConfidence('ownerName')}%
              </span>
            </div>
            <div class="text-sm text-slate-300">${contact.ownerName || 'No identificado'}</div>
            ${fieldProv.ownerName ? `
              <div class="mt-1 text-[10px] text-slate-500 font-mono">
                Fuente: ${getSource('ownerName')} · ${getStatus('ownerName')}
              </div>
            ` : ''}
          </div>

          <div class="bg-slate-900/50 border border-slate-700/50 rounded-lg p-3">
            <div class="flex items-center gap-2 mb-2">
              <span class="text-lg">🏭</span>
              <span class="font-semibold text-white">Operador / Facility Manager</span>
              <span class="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-400 border border-slate-700">
                Conf: ${getConfidence('operator')}%
              </span>
            </div>
            <div class="text-sm text-slate-300">${contact.operator || contact.propertyManager || 'No identificado'}</div>
            ${fieldProv.operator ? `
              <div class="mt-1 text-[10px] text-slate-500 font-mono">
                Fuente: ${getSource('operator')} · ${getStatus('operator')}
              </div>
            ` : ''}
          </div>

          <div class="bg-slate-900/50 border border-slate-700/50 rounded-lg p-3">
            <div class="flex items-center gap-2 mb-2">
              <span class="text-lg">🏪</span>
              <span class="font-semibold text-white">Inquilino Principal</span>
              <span class="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-400 border border-slate-700">
                Conf: ${getConfidence('primaryTenant')}%
              </span>
            </div>
            <div class="text-sm text-slate-300">${contact.primaryTenant || 'No identificado'}</div>
            ${contact.multiTenantNeedsReview ? `
              <div class="mt-1 text-[10px] text-amber-300">⚠️ Multi-inquilino detectado - requiere revisión manual</div>
            ` : ''}
            ${contact.tenants && contact.tenants.length > 0 ? `
              <div class="mt-1 text-[10px] text-slate-400">
                Inquilinos: ${contact.tenants.map(t => t.name).join(', ')}
              </div>
            ` : ''}
          </div>
        </div>

        <!-- Contactos Directos -->
        <div class="mt-3 space-y-2">
          <h4 class="text-xs font-semibold text-slate-400 uppercase tracking-wider">Contactos Directos</h4>
          
          <div class="bg-slate-900/50 border border-slate-700/50 rounded-lg p-3">
            <div class="flex items-center gap-2 mb-2">
              <span class="text-lg">📞</span>
              <span class="font-semibold text-white">Teléfono</span>
              <span class="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-400 border border-slate-700">
                Conf: ${getConfidence('phone')}%
              </span>
            </div>
            <div class="text-sm text-slate-300 break-all">${contact.phone || 'No disponible'}</div>
            ${contact.altPhone ? `<div class="text-[10px] text-slate-500 mt-1">Alt: ${contact.altPhone}</div>` : ''}
            ${fieldProv.phone ? `
              <div class="mt-1 text-[10px] text-slate-500 font-mono">
                Fuente: ${getSource('phone')} · ${getStatus('phone')}
              </div>
            ` : ''}
          </div>

          <div class="bg-slate-900/50 border border-slate-700/50 rounded-lg p-3">
            <div class="flex items-center gap-2 mb-2">
              <span class="text-lg">📧</span>
              <span class="font-semibold text-white">Email</span>
              <span class="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-400 border border-slate-700">
                Conf: ${getConfidence('email')}%
              </span>
            </div>
            <div class="text-sm text-slate-300 break-all">${contact.email || 'No disponible'}</div>
            ${contact.emailProvider ? `<div class="text-[10px] text-slate-500 mt-1">Proveedor: ${contact.emailProvider}</div>` : ''}
            ${fieldProv.email ? `
              <div class="mt-1 text-[10px] text-slate-500 font-mono">
                Fuente: ${getSource('email')} · ${getStatus('email')}
              </div>
            ` : ''}
          </div>

          <div class="bg-slate-900/50 border border-slate-700/50 rounded-lg p-3">
            <div class="flex items-center gap-2 mb-2">
              <span class="text-lg">🌐</span>
              <span class="font-semibold text-white">Sitio Web</span>
              <span class="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-400 border border-slate-700">
                Conf: ${getConfidence('website')}%
              </span>
            </div>
            <div class="text-sm text-slate-300 break-all">${contact.website ? `<a href="${contact.website}" target="_blank" class="text-cyan-400 hover:underline">${contact.website}</a>` : 'No disponible'}</div>
            ${contact.registrantOrg ? `<div class="text-[10px] text-slate-500 mt-1">Registrante: ${contact.registrantOrg}</div>` : ''}
            ${fieldProv.website ? `
              <div class="mt-1 text-[10px] text-slate-500 font-mono">
                Fuente: ${getSource('website')} · ${getStatus('website')}
              </div>
            ` : ''}
          </div>
        </div>

        <!-- Decision Makers -->
        ${contact.decisionMakers && contact.decisionMakers.length > 0 ? `
        <div class="mt-3">
          <h4 class="text-xs font-semibold text-slate-400 uppercase tracking-wider">Decision Makers Identificados</h4>
          <div class="space-y-2">
            ${contact.decisionMakers.map((dm, i) => `
              <div class="bg-slate-900/50 border border-slate-700/50 rounded-lg p-3">
                <div class="flex items-center gap-2 mb-1">
                  <span class="text-lg">${i === 0 ? '👑' : '👤'}</span>
                  <span class="font-semibold text-white">${dm.name}</span>
                  <span class="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-400 border border-slate-700">
                    Conf: ${getConfidence('decisionMakers')}%
                  </span>
                </div>
                <div class="text-[11px] text-slate-400 ml-6">${dm.title || 'Cargo no especificado'}</div>
                ${dm.profileUrl ? `<div class="text-[10px] text-cyan-400 ml-6 mt-1"><a href="${dm.profileUrl}" target="_blank" class="hover:underline">LinkedIn</a></div>` : ''}
                <div class="text-[9px] text-slate-500 ml-6 mt-1">Fuente: ${dm.source || 'N/D'}</div>
              </div>
            `).join('')}
          </div>
        </div>
        ` : ''}

        <!-- Parcel Info -->
        ${contact.parcel ? `
        <div class="mt-3 p-3 bg-indigo-950/40 border border-indigo-700/40 rounded-lg">
          <h4 class="text-xs font-semibold text-indigo-200 uppercase tracking-wider mb-2">Datos Catastrales (NJOGIS MOD-IV)</h4>
          <div class="grid grid-cols-2 gap-1 text-[11px] text-slate-300">
            <div><span class="font-semibold text-white">PIN:</span> ${contact.parcel.pamsPin || 'N/D'}</div>
            <div><span class="font-semibold text-white">Municipio:</span> ${contact.parcel.munName || 'N/D'}</div>
            <div><span class="font-semibold text-white">Block / Lot:</span> ${contact.parcel.block || 'N/D'} / ${contact.parcel.lot || 'N/D'}</div>
            <div><span class="font-semibold text-white">Dirección:</span> ${contact.parcel.propLoc || 'N/D'}</div>
            <div><span class="font-semibold text-white">Clase:</span> ${contact.parcel.propClassLabel || contact.parcel.propClass || 'N/D'}</div>
            <div><span class="font-semibold text-white">Año Const.:</span> ${contact.parcel.yrBuilt || 'N/D'}</div>
            <div><span class="font-semibold text-white">Valor Neto:</span> ${contact.parcel.netValue ? `$${Number(contact.parcel.netValue).toLocaleString()}` : 'N/D'}</div>
            <div><span class="font-semibold text-white">Impuesto/año:</span> ${contact.parcel.lastYrTax ? `$${Number(contact.parcel.lastYrTax).toLocaleString()}` : 'N/D'}</div>
            <div class="col-span-2"><span class="font-semibold text-white">Owner (Catastro):</span> ${contact.parcel.ownerName || 'N/D'}</div>
            <div class="col-span-2"><span class="font-semibold text-white">Mailing:</span> ${contact.parcel.mailAddress || 'N/D'}</div>
          </div>
        </div>
        ` : ''}
      </div>
    `;
  }
}

// Export for module system
if (typeof module !== 'undefined' && module.exports) {
  module.exports = CommercialPanel;
} else {
  window.CommercialPanel = CommercialPanel;
}