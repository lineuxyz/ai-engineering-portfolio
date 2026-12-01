# Error analysis

System: `few-shot-large`. Errors below come from the system with the highest macro F1.
Fill in each **Comment** line by hand: why did the system get this wrong?

## 1. case `f9e24b292db472d101af0508ac4c019d:ed657707e074ec97427d985ed5c4d21f`

> Veio faltando uma cadeira

- Gold reason: `not_received`
- Predicted reason: `wrong_or_defective`
- Summary produced: Pedido chegou faltando uma cadeira; cliente não informou o que deseja.

**Comment:** 

## 2. case `6a91e35dd43fa13587108e698937cef8:bfd31c6f76ff82a41e7beb05565aec4d`

> Não sei quem foi a responsável pelo transtorno, mas mendiguei atenção sobre esse pedido. Tentei cancelá-lo inúmeras vezes. Espero a fatura do mês que vem para saber se realmente o cancelaram.

- Gold reason: `billing`
- Predicted reason: `other`
- Summary produced: Tentou cancelar o pedido várias vezes sem atenção; não sabe se foi cancelado e quer confirmação antes da próxima fatura.

**Comment:** 

## 3. case `f0f4e887d46e6a89cb53632803a08ec5:8e4090f70c05cc129247bc0edc095dbd`

> Não recebi o produto, recebi um email de vocês cancelando meu pedido e quero o meu dinheiro de volta,

- Gold reason: `billing`
- Predicted reason: `not_received`
- Summary produced: Pedido cancelado por e-mail sem entrega do produto; cliente quer reembolso.

**Comment:** 

## 4. case `8f7ccbf41892b4e44aa40361a5cb4350:31a1a43e09fe1f26cdcb077099cadf82`

> Comprei no cartão de crédito e dai ! O produto não veio e foi faturado a compra no meu cartão ! Agora estou a espera do reembolso ! Pra eu não ter ki tomar outras medidas ! Pois cade os direitos do c

- Gold reason: `billing`
- Predicted reason: `not_received`
- Summary produced: Produto não entregue, mas a compra foi cobrada no cartão; quer reembolso e ameaça tomar outras medidas (direitos do consumidor).

**Comment:** 

## 5. case `8785258463b2027ec299758836a9a856:bc54c3719175670ad9effca0e152ec38`

> o produto demora demais a chegar o mesmo veio com defeito. nao se consegue falar direto com a americana ou o fabricante

- Gold reason: `wrong_or_defective`
- Predicted reason: `late_delivery`
- Summary produced: Produto demorou demais a chegar e veio com defeito; não consegue falar com a loja nem o fabricante. Não diz o que quer.

**Comment:** 

## 6. case `ca13795db8e305829cb406ef608d87f9:013e9c654a339d80b53513da3c1ea437`

> Recebi um comunicado que não teria o produto no estoque da loja, foi feito o cancelamento e estou aguardando o estorno do valor pago

- Gold reason: `billing`
- Predicted reason: `not_received`
- Summary produced: Pedido cancelado por falta de estoque; cliente aguarda o estorno do valor pago.

**Comment:** 

## 7. case `4826ebab1e7f7b7948d9c2ff1b0bfa86:9f7b176cfbef1c9773aa351fa964e124`

> Não recebi na quantidade comprada.... Comprei 2 e só me entregaram 1....... A lannister.com vacilou feio...... Ainda estou esperando o contato da empresa para acertar comigo.....

- Gold reason: `not_received`
- Predicted reason: `wrong_or_defective`
- Summary produced: Comprou 2 unidades e recebeu só 1; aguarda contato da empresa para resolver.

**Comment:** 

## 8. case `fbd9cc5a7770c84243e9701ac9ac2309:75f1f96566e2fbecc5fe22dd4f16f8e8`

> Demorando muito a entrega

- Gold reason: `late_delivery`
- Predicted reason: `not_received`
- Summary produced: Cliente reclama que a entrega está demorando muito; pedido ainda não chegou e não diz o que deseja.

**Comment:** 

## 9. case `41d1f817a158fe835109e49823d07868:794fe563dd7bc49998f96c29d3e5152a`

> O anúncio é de um combo de 2 produtos, mas veio apenas um.

- Gold reason: `not_received`
- Predicted reason: `wrong_or_defective`
- Summary produced: Comprou combo anunciado com 2 produtos, mas recebeu apenas um; não diz o que deseja.

**Comment:** 

## 10. case `d314664021ae76ad5cd79e7924b9f46c:8deef23d1fd8c6c5f9f3d449baec0648`

> Comprei 4 itens, porém, chegou somente 1, o pior é que com a nota fiscal dos 4 que eu havia comprado como se naquela embalagem estivesse todos itens. Demora na resolução do problema ocorrido.

- Gold reason: `not_received`
- Predicted reason: `wrong_or_defective`
- Summary produced: Comprou 4 itens e recebeu só 1, com nota fiscal dos 4; reclama da demora na solução. Não diz o que quer.

**Comment:** 
