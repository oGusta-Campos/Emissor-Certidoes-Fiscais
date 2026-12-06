const assert = require('node:assert/strict');

require('../../extension/portal_routing.js');

const {urlFor, scopeMatches} = globalThis.PortalRouting;

assert.equal(
  urlFor({kind: 'FEDERAL', seller: {type: 'PF'}}),
  'https://servicos.receitafederal.gov.br/servico/certidoes/#/home/cpf',
);
assert.equal(
  urlFor({kind: 'FEDERAL', seller: {type: 'PJ'}}),
  'https://servicos.receitafederal.gov.br/servico/certidoes/#/home/cnpj',
);
assert.equal(
  urlFor({kind: 'TJGO_SECOND', seller: {type: 'PJ'}}),
  'https://projudi.tjgo.jus.br/CertidaoSegundoGrauNegativaPositivaPublicaPJ?PaginaAtual=1',
);

const item = {kind: 'TJGO_SECOND', seller: {type: 'PJ'}};
assert.equal(
  scopeMatches(item, 'https://projudi.tjgo.jus.br/CertidaoSegundoGrauNegativaPositivaPublicaPJ'),
  true,
);
assert.equal(scopeMatches(item, 'https://example.test/CertidaoSegundoGrauNegativaPositivaPublicaPJ'), false);
assert.equal(
  scopeMatches({kind: 'RURAL_CCIR'}, 'https://sncr.serpro.gov.br/ccir/opcoesCcir?windowId=327'),
  true,
);
assert.equal(
  scopeMatches({kind: 'RURAL_CCIR'}, 'https://example.test/ccir/opcoesCcir'),
  false,
);

process.stdout.write('portal routing tests passed\n');
