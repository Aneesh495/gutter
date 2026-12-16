<xsl:stylesheet version="3.0"
  xmlns:xsl="http://www.w3.org/1999/XSL/Transform"
  xmlns:db="http://docbook.org/ns/docbook"
  exclude-result-prefixes="#all">
  <xsl:output method="json" indent="yes"/>
  <xsl:key name="anchors" match="db:*[@xml:id]" use="string(@xml:id)"/>

  <xsl:template match="/">
    <xsl:variable name="anchors" select="//db:*[@xml:id]"/>
    <xsl:variable name="links" select="//db:xref[@linkend] | //db:link[@linkend]"/>
    <xsl:variable name="findings" as="map(*)*">
      <xsl:for-each-group select="$anchors" group-by="string(@xml:id)">
        <xsl:sort select="current-grouping-key()" collation="http://www.w3.org/2005/xpath-functions/collation/codepoint"/>
        <xsl:if test="count(current-group()) gt 1">
          <xsl:sequence select="map {
            'code': 'duplicate-anchor', 'target': current-grouping-key(),
            'count': count(current-group())
          }"/>
        </xsl:if>
      </xsl:for-each-group>
      <xsl:for-each select="$links">
        <xsl:variable name="target" select="string(@linkend)"/>
        <xsl:variable name="matches" select="count(key('anchors', $target))"/>
        <xsl:if test="$matches ne 1">
          <xsl:sequence select="map {
            'code': if ($matches eq 0) then 'missing-target' else 'ambiguous-target',
            'target': $target, 'source': ancestor-or-self::db:*[@xml:id][1]/@xml:id ! string(.)
          }"/>
        </xsl:if>
      </xsl:for-each>
    </xsl:variable>
    <xsl:sequence select="map {
      'format': 1, 'anchors': count($anchors), 'references': count($links),
      'findings': array { $findings }
    }"/>
  </xsl:template>
</xsl:stylesheet>
