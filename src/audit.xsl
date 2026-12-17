<xsl:stylesheet version="3.0"
  xmlns:xsl="http://www.w3.org/1999/XSL/Transform"
  xmlns:xs="http://www.w3.org/2001/XMLSchema"
  xmlns:map="http://www.w3.org/2005/xpath-functions/map"
  xmlns:g="urn:gutter:audit"
  xmlns:db="http://docbook.org/ns/docbook"
  xmlns:xlink="http://www.w3.org/1999/xlink"
  exclude-result-prefixes="#all">
  <xsl:output method="json" indent="yes"/>
  <xsl:param name="baseline" as="document-node()?" select="()"/>
  <xsl:param name="include-locations" as="xs:boolean" select="false()"/>
  <xsl:variable name="report-format" as="xs:integer" select="if ($include-locations) then 2 else 1"/>
  <xsl:key name="anchors" match="db:*[@xml:id]" use="string(@xml:id)"/>

  <xsl:function name="g:locate" as="map(*)">
    <xsl:param name="finding" as="map(*)"/>
    <xsl:param name="nodes" as="element()+"/>
    <xsl:sequence select="if ($include-locations)
      then map:put($finding, 'locations', array { $nodes ! path(.) })
      else $finding"/>
  </xsl:function>

  <xsl:function name="g:bare-fragment" as="xs:string?">
    <xsl:param name="link" as="element()"/>
    <xsl:variable name="href" select="string($link/@xlink:href)"/>
    <xsl:variable name="id" select="substring($href, 2)"/>
    <!-- A bare NCName is a local anchor, not a URL to resolve or fetch.
         Skip explicit base changes and extended XLink endpoints. -->
    <xsl:sequence select="if (
      starts-with($href, '#') and not(matches($id, '\s')) and $id castable as xs:NCName
      and (not($link/@xlink:type) or $link/@xlink:type eq 'simple')
      and not($link/ancestor-or-self::*[@xml:base ne ''])
    ) then $id else ()"/>
  </xsl:function>

  <xsl:function name="g:audit" as="map(*)">
    <xsl:param name="document" as="document-node()"/>
    <xsl:variable name="anchors" select="$document//db:*[@xml:id]"/>
    <xsl:variable name="links" select="
      $document//db:xref[@linkend] | $document//db:link[@linkend] |
      $document//db:*[not(@linkend)][@xlink:href][exists(g:bare-fragment(.))]
    "/>
    <xsl:variable name="findings" as="map(*)*">
      <xsl:for-each-group select="$anchors" group-by="string(@xml:id)">
        <xsl:sort select="current-grouping-key()" collation="http://www.w3.org/2005/xpath-functions/collation/codepoint"/>
        <xsl:if test="count(current-group()) gt 1">
          <xsl:sequence select="g:locate(map {
            'code': 'duplicate-anchor', 'target': current-grouping-key(),
            'count': count(current-group())
          }, current-group())"/>
        </xsl:if>
      </xsl:for-each-group>
      <xsl:for-each select="$links">
        <xsl:variable name="target" select="if (@linkend) then string(@linkend) else g:bare-fragment(.)"/>
        <xsl:variable name="matches" select="count(key('anchors', $target, $document))"/>
        <xsl:if test="$matches ne 1">
          <xsl:sequence select="g:locate(map {
            'code': if ($matches eq 0) then 'missing-target' else 'ambiguous-target',
            'target': $target, 'source': ancestor-or-self::db:*[@xml:id][1]/@xml:id ! string(.)
          }, .)"/>
        </xsl:if>
      </xsl:for-each>
    </xsl:variable>
    <xsl:sequence select="map {
      'format': $report-format, 'anchors': count($anchors), 'references': count($links),
      'findings': array { $findings }
    }"/>
  </xsl:function>

  <xsl:function name="g:identity" as="xs:string">
    <xsl:param name="finding" as="map(*)"/>
    <xsl:sequence select="serialize(
      [$finding?code, $finding?target, $finding?source],
      map { 'method': 'json' }
    )"/>
  </xsl:function>

  <xsl:function name="g:counts" as="map(xs:string, xs:integer)">
    <xsl:param name="findings" as="map(*)*"/>
    <xsl:map>
      <xsl:for-each-group select="$findings" group-by="g:identity(.)">
        <xsl:map-entry key="current-grouping-key()" select="count(current-group())"/>
      </xsl:for-each-group>
    </xsl:map>
  </xsl:function>

  <xsl:function name="g:mark" as="map(*)*">
    <xsl:param name="findings" as="map(*)*"/>
    <xsl:param name="other" as="map(xs:string, xs:integer)"/>
    <!-- Consume matching occurrences in order, not just distinct signatures. -->
    <xsl:iterate select="$findings">
      <xsl:param name="seen" as="map(xs:string, xs:integer)" select="map {}"/>
      <xsl:variable name="identity" select="g:identity(.)"/>
      <xsl:variable name="index" select="($seen($identity), 0)[1] + 1"/>
      <xsl:sequence select="map {
        'finding': ., 'matched': $index le ($other($identity), 0)[1]
      }"/>
      <xsl:next-iteration>
        <xsl:with-param name="seen" select="map:put($seen, $identity, $index)"/>
      </xsl:next-iteration>
    </xsl:iterate>
  </xsl:function>

  <xsl:template match="/">
    <xsl:variable name="current" select="g:audit(.)"/>
    <xsl:choose>
      <xsl:when test="exists($baseline)">
        <xsl:variable name="old" select="g:audit($baseline)?findings?*"/>
        <xsl:variable name="new" select="$current?findings?*"/>
        <xsl:variable name="old-duplicate-counts" as="map(xs:string, xs:integer)">
          <xsl:map>
            <xsl:for-each select="$old[?code eq 'duplicate-anchor']">
              <xsl:map-entry key="?target" select="?count"/>
            </xsl:for-each>
          </xsl:map>
        </xsl:variable>
        <xsl:variable name="marked" as="map(*)*">
          <xsl:for-each select="g:mark($new, g:counts($old))">
            <xsl:variable name="f" select="?finding"/>
            <xsl:variable name="worse" select="$f?code eq 'duplicate-anchor' and
              $f?count gt $old-duplicate-counts($f?target)"/>
            <xsl:sequence select="map:put(., 'introduced', not(?matched) or $worse)"/>
          </xsl:for-each>
        </xsl:variable>
        <xsl:sequence select="map {
          'format': $report-format, 'kind': 'comparison',
          'introduced': array { $marked[?introduced]?finding },
          'persisting': array { $marked[not(?introduced)]?finding },
          'resolved': array { g:mark($old, g:counts($new))[not(?matched)]?finding }
        }"/>
      </xsl:when>
      <xsl:otherwise>
        <xsl:sequence select="$current"/>
      </xsl:otherwise>
    </xsl:choose>
  </xsl:template>
</xsl:stylesheet>
