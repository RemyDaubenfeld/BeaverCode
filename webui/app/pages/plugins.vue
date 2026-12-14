<template>
  <div class="px-6 py-4 max-w-5xl">
    <Tabs v-model="tab" :tabs="TABS" label="Plugins" id-prefix="plugins" />

    <div :id="`plugins-panel-${tab}`" role="tabpanel" :aria-labelledby="`plugins-tab-${tab}`">
      <!-- Contenu à venir avec le harnais (étape 8 de la feuille de route) : les formats viennent d'OpenFox
           (mcpServers, *.agent.md, SKILL.md, *.command.md) -->
      <p class="text-sm text-bc-text-secondary">À venir avec le harnais.</p>
    </div>
  </div>
</template>

<script setup>
// MCP, agents, skills et commandes du harnais : une page à onglets plutôt qu'une entrée de menu par élément
const TABS = [
  { id: 'mcp', label: 'MCP' },
  { id: 'agents', label: 'Agents' },
  { id: 'skills', label: 'Skills' },
  { id: 'commandes', label: 'Commandes' },
]
const tab = useTabQuery(TABS.map((t) => t.id))
</script>
