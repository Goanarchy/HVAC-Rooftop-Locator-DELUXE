/**
 * Drawer Panel Index - Central export for all drawer panels
 * Manages lazy loading and coordination of Technical, Commercial, Regulatory panels
 */

import TechnicalPanel from './technicalPanel.js';
import CommercialPanel from './commercialPanel.js';
import RegulatoryPanel from './regulatoryPanel.js';

class DrawerManager {
  constructor(app) {
    this.app = app;
    this.panels = {
      technical: new TechnicalPanel(app),
      commercial: new CommercialPanel(app),
      regulatory: new RegulatoryPanel(app),
    };
    this.activePanel = 'technical';
    this.panelOrder = ['technical', 'commercial', 'regulatory'];
    this.panelLabels = {
      technical: { label: '🔧 Técnico', icon: '⚙️' },
      commercial: { label: '💼 Comercial', icon: '💼' },
      regulatory: { label: '📋 Regulatorio', icon: '📋' },
    };
  }

  render(b) {
    if (!b) return '';
    
    // Render active panel
    const activePanel = this.panels[this.activePanel];
    if (!activePanel) return '';
    
    return activePanel.render(b);
  }

  renderTabs() {
    return `
      <div class="drawer-tabs flex gap-1 mb-3 border-b border-slate-700/50 pb-1" role="tablist">
        ${this.panelOrder.map(key => `
          <button 
            role="tab"
            aria-selected="${this.activePanel === key}"
            onclick="HVACApp.setDrawerPanel('${key}')"
            class="flex-1 py-2 px-3 text-[11px] font-bold rounded-t-lg transition-all ${
              this.activePanel === key
                ? 'bg-cyan-600/20 text-cyan-300 border-b-2 border-cyan-400'
                : 'text-slate-400 hover:text-slate-200 hover:bg-slate-800/50'
            }"
            title="${this.panelLabels[key].label}"
          >
            <span class="flex items-center justify-center gap-1">
              <span>${this.panelLabels[key].icon}</span>
              <span>${this.panelLabels[key].label.split(' ')[1]}</span>
            </span>
          </button>
        `).join('')}
      </div>
    `;
  }

  setActivePanel(panelKey) {
    if (this.panels[panelKey]) {
      this.activePanel = panelKey;
      return true;
    }
    return false;
  }

  getActivePanel() {
    return this.activePanel;
  }

  // Lazy load panel content when tab is activated
  async loadPanel(panelKey, building) {
    const panel = this.panels[panelKey];
    if (!panel) return '';
    
    // Panel is already instantiated, just render
    return panel.render(building);
  }
}

// Export
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { DrawerManager, TechnicalPanel, CommercialPanel, RegulatoryPanel };
} else {
  window.DrawerManager = DrawerManager;
  window.TechnicalPanel = TechnicalPanel;
  window.CommercialPanel = CommercialPanel;
  window.RegulatoryPanel = RegulatoryPanel;
}