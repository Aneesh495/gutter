<xsl:stylesheet version="3.0"
  xmlns:xsl="http://www.w3.org/1999/XSL/Transform"
  xmlns:xs="http://www.w3.org/2001/XMLSchema"
  xmlns:fn="http://www.w3.org/2005/xpath-functions"
  xmlns:array="http://www.w3.org/2005/xpath-functions/array"
  xmlns:map="http://www.w3.org/2005/xpath-functions/map"
  xmlns:g="urn:gutter:audit"
  xmlns:db="http://docbook.org/ns/docbook"
  xmlns:xlink="http://www.w3.org/1999/xlink"
  exclude-result-prefixes="#all">
  <xsl:output method="json" indent="yes"/>
  <xsl:param name="baseline" as="document-node()?" select="()"/>
  <xsl:param name="corpus" as="map(xs:string, document-node())" select="map {}"/>
  <xsl:param name="baseline-corpus" as="map(xs:string, document-node())" select="map {}"/>
  <xsl:param name="document-names" as="map(xs:string, xs:string)" select="map {}"/>
  <xsl:param name="baseline-document-names" as="map(xs:string, xs:string)" select="map {}"/>
  <xsl:param name="source-path" as="xs:string?" select="()"/>
  <xsl:param name="include-locations" as="xs:boolean" select="false()"/>
  <xsl:param name="include-baseline-state" as="xs:boolean" select="false()"/>
  <xsl:param name="rename-document" as="xs:string?" select="()"/>
  <xsl:param name="rename-old" as="xs:string?" select="()"/>
  <xsl:param name="rename-new" as="xs:string?" select="()"/>
  <xsl:param name="plan-rename" as="xs:boolean" select="false()"/>
  <xsl:param name="review-paths-json" as="xs:string" select="'[]'"/>
  <xsl:variable name="report-format" as="xs:integer" select="if ($include-locations) then 2 else 1"/>
  <xsl:variable name="olink-role" as="xs:string" select="'http://docbook.org/xlink/role/olink'"/>
  <xsl:key name="anchors" match="db:*[@xml:id]" use="string(@xml:id)"/>
  <xsl:key name="index-range-ends"
    match="db:indexterm[@class = 'endofrange'][@startref]" use="normalize-space(@startref)"/>

  <xsl:function name="g:locate" as="map(*)">
    <xsl:param name="finding" as="map(*)"/>
    <xsl:param name="nodes" as="element()+"/>
    <xsl:sequence select="if ($include-locations)
      then map:put($finding, 'locations', array { $nodes ! path(.) })
      else $finding"/>
  </xsl:function>

  <xsl:function name="g:simple-href" as="xs:string?">
    <xsl:param name="link" as="element()"/>
    <!-- No base changes or extended XLink endpoints. -->
    <xsl:sequence select="$link/@xlink:href[
      (not($link/@xlink:type) or $link/@xlink:type eq 'simple')
      and not($link/ancestor-or-self::*[@xml:base ne ''])
    ] ! string(.)"/>
  </xsl:function>

  <xsl:function name="g:bare-fragment" as="xs:string?">
    <xsl:param name="link" as="element()"/>
    <xsl:variable name="href" select="g:simple-href($link)"/>
    <xsl:variable name="id" select="substring($href, 2)"/>
    <!-- A bare NCName is a local anchor, not a URL to resolve or fetch. -->
    <xsl:sequence select="if (
      starts-with($href, '#') and not(matches($id, '\s')) and $id castable as xs:NCName
    ) then $id else ()"/>
  </xsl:function>

  <xsl:function name="g:cross-reference" as="map(*)?">
    <xsl:param name="link" as="element()"/>
    <xsl:param name="source" as="xs:string"/>
    <xsl:variable name="href" select="g:simple-href($link)"/>
    <xsl:variable name="relative" select="substring-before($href, '#')"/>
    <xsl:variable name="fragment" select="substring-after($href, '#')"/>
    <!-- Normalize only logical names. Never call a document or URI resolver. -->
    <xsl:if test="string-length($relative) le 1024 and
      matches($relative, '^[\p{L}\p{N}\p{M}_.~-]+(/[\p{L}\p{N}\p{M}_.~-]+)*$') and
      not(matches($fragment, '\s')) and $fragment castable as xs:NCName">
      <xsl:variable name="source-parts" select="tokenize($source, '/')"/>
      <xsl:variable name="directions" select="tokenize($relative, '/')"/>
      <xsl:variable name="final" as="map(*)" select="fold-left(
        $directions,
        map {'parts': subsequence($source-parts, 1, count($source-parts) - 1), 'escaped': false()},
        function($state, $part) {
          if ($state?escaped or $part eq '.') then $state
          else if ($part eq '..') then
            if (empty($state?parts)) then map {'escaped': true()}
            else map:put($state, 'parts', subsequence($state?parts, 1, count($state?parts) - 1))
          else map:put($state, 'parts', ($state?parts, $part))
        }
      )"/>
      <xsl:if test="not($final?escaped) and not($directions[last()] = ('.', '..'))">
        <xsl:sequence select="map {'target-path': string-join($final?parts, '/'), 'target': $fragment}"/>
      </xsl:if>
    </xsl:if>
  </xsl:function>

  <!-- Shared typed-IDREF semantics: cardinality takes precedence over target kind. -->
  <xsl:function name="g:typed-idref-code" as="xs:string?">
    <xsl:param name="matches" as="element()*"/>
    <xsl:param name="expected" as="xs:QName+"/>
    <xsl:param name="stem" as="xs:string"/>
    <xsl:sequence select="if (empty($matches)) then concat('missing-', $stem)
      else if (count($matches) gt 1) then concat('ambiguous-', $stem)
      else if (not(node-name($matches[1]) = $expected)) then concat('wrong-', $stem, '-kind')
      else ()"/>
  </xsl:function>

  <xsl:function name="g:callout-findings" as="map(*)*">
    <xsl:param name="callout" as="element(db:callout)"/>
    <xsl:param name="document" as="document-node()"/>
    <xsl:variable name="source" select="$callout/ancestor-or-self::db:*[@xml:id][1]/@xml:id ! string(.)"/>
    <xsl:variable name="ids" select="tokenize(normalize-space($callout/@arearefs), '\s+')"/>
    <!-- A present but blank IDREFS list has no usable mark. -->
    <xsl:for-each select="if (exists($ids)) then $ids else ''">
      <xsl:variable name="target" select="."/>
      <xsl:variable name="code" as="xs:string?">
        <xsl:choose>
          <xsl:when test="$target eq ''"><xsl:sequence select="'empty-callout-areas'"/></xsl:when>
          <xsl:when test="not($target castable as xs:NCName)">
            <xsl:sequence select="'invalid-callout-area-id'"/>
          </xsl:when>
          <xsl:otherwise>
            <xsl:variable name="marks" select="key('anchors', $target, $document)"/>
            <xsl:sequence select="g:typed-idref-code($marks, (xs:QName('db:co'), xs:QName('db:area'), xs:QName('db:areaset')), 'callout-area')"/>
          </xsl:otherwise>
        </xsl:choose>
      </xsl:variable>
      <xsl:if test="exists($code)">
        <xsl:sequence select="g:locate(map {'code': $code, 'target': $target, 'source': $source}, $callout)"/>
      </xsl:if>
    </xsl:for-each>
  </xsl:function>

  <xsl:function name="g:named-reference" as="map(*)?">
    <xsl:param name="link" as="element()"/>
    <xsl:param name="name" as="xs:string"/>
    <xsl:param name="target" as="xs:string"/>
    <xsl:param name="names" as="map(xs:string, xs:string)"/>
    <!-- Our convention is an exact logical name and a bare xml:id. No URI resolver. -->
    <xsl:if test="$name ne '' and string-length($name) le 1024 and not(matches($name, '[^!-~]'))
      and not(contains($name, '#')) and not(matches($target, '\s'))
      and $target castable as xs:NCName">
      <xsl:sequence select="map {
        'node': $link, 'target': $target, 'target-document': $name, 'target-path': $names($name)
      }"/>
    </xsl:if>
  </xsl:function>

  <xsl:function name="g:index-finding" as="map(*)">
    <xsl:param name="marker" as="element(db:indexterm)"/>
    <xsl:param name="target" as="xs:string"/>
    <xsl:param name="code" as="xs:string"/>
    <xsl:sequence select="g:locate(map {
      'code': $code, 'target': $target,
      'source': $marker/ancestor-or-self::db:*[@xml:id][1]/@xml:id ! string(.)
    }, $marker)"/>
  </xsl:function>

  <xsl:function name="g:index-range-findings" as="map(*)*">
    <xsl:param name="document" as="document-node()"/>
    <xsl:for-each select="$document//db:indexterm[@class = 'endofrange']">
      <xsl:variable name="end" select="."/>
      <xsl:variable name="id" select="normalize-space(@startref)"/>
      <xsl:variable name="starts" select="key('anchors', $id, $document)"/>
      <xsl:variable name="code" as="xs:string?" select="
        if ($id eq '' or empty($starts)) then 'missing-index-range-start'
        else if (count($starts) gt 1) then 'ambiguous-index-range-start'
        else if (not($starts[self::db:indexterm[@class = 'startofrange']]))
          then 'wrong-index-range-start-kind'
        else if (exists($starts[. >> $end])) then 'reversed-index-range'
        else ()"/>
      <xsl:if test="exists($code)">
        <xsl:sequence select="g:index-finding(., $id, $code)"/>
      </xsl:if>
    </xsl:for-each>
    <xsl:for-each select="$document//db:indexterm[@class = 'startofrange'][@xml:id]">
      <xsl:variable name="start" select="."/>
      <xsl:variable name="id" select="string(@xml:id)"/>
      <!-- Duplicate IDs already have an anchor finding; do not choose a start. -->
      <xsl:if test="count(key('anchors', $id, $document)) eq 1">
        <xsl:variable name="ends" select="key('index-range-ends', $id, $document)"/>
        <xsl:choose>
          <xsl:when test="empty($ends)">
            <xsl:sequence select="g:index-finding($start, $id, 'missing-index-range-end')"/>
          </xsl:when>
          <xsl:otherwise>
            <!-- Reversed markers are already reported. Keep the first later one. -->
            <xsl:sequence select="$ends[. >> $start][position() gt 1] !
              g:index-finding(., $id, 'extra-index-range-end')"/>
          </xsl:otherwise>
        </xsl:choose>
      </xsl:if>
    </xsl:for-each>
  </xsl:function>

  <xsl:function name="g:index-zone-findings" as="map(*)*">
    <xsl:param name="document" as="document-node()"/>
    <xsl:for-each select="$document//db:indexterm[@zone]">
      <xsl:variable name="marker" select="."/>
      <xsl:variable name="ids" select="tokenize(normalize-space(@zone), '\s+')"/>
      <!-- Report a bad ID once per marker, in first-reference order. -->
      <xsl:for-each-group select="if (exists($ids)) then $ids else ''" group-by=".">
        <xsl:variable name="id" select="current-grouping-key()"/>
        <xsl:variable name="code" as="xs:string?">
          <xsl:choose>
            <xsl:when test="$id eq ''"><xsl:sequence select="'empty-index-zones'"/></xsl:when>
            <xsl:when test="not($id castable as xs:NCName)">
              <xsl:sequence select="'invalid-index-zone-id'"/>
            </xsl:when>
            <xsl:otherwise>
              <xsl:variable name="matches" select="count(key('anchors', $id, $document))"/>
              <xsl:sequence select="if ($matches eq 0) then 'missing-index-zone'
                else if ($matches gt 1) then 'ambiguous-index-zone'
                else ()"/>
            </xsl:otherwise>
          </xsl:choose>
        </xsl:variable>
        <xsl:if test="exists($code)">
          <xsl:sequence select="g:index-finding($marker, $id, $code)"/>
        </xsl:if>
      </xsl:for-each-group>
    </xsl:for-each>
  </xsl:function>

  <!-- Shared navigation inventory: audit and graph use exactly one resolver. -->
  <xsl:function name="g:links" as="map(*)*">
    <xsl:param name="document" as="document-node()"/>
    <xsl:param name="source-path" as="xs:string?"/>
    <xsl:param name="names" as="map(xs:string, xs:string)"/>
    <xsl:variable name="named-mode" select="map:size($names) gt 0"/>
    <xsl:variable name="named-links" select="if ($named-mode)
      then $document//db:olink[@targetdoc and @targetptr]
        [not(@xlink:href or @linkend or @localinfo or @type)]
        [not(ancestor-or-self::*[@xml:base ne ''])]
      else ()"/>
    <xsl:variable name="links" as="map(*)*">
      <xsl:for-each select="$document//db:xref[@linkend] | $document//db:link[@linkend] |
                             $document//db:*[not(@linkend)][@xlink:href] | $named-links">
        <xsl:variable name="local" select="if (@linkend) then normalize-space(@linkend) else g:bare-fragment(.)"/>
        <xsl:choose>
          <xsl:when test="self::db:olink and not(@xlink:href)">
            <xsl:sequence select="g:named-reference(., string(@targetdoc), string(@targetptr), $names)"/>
          </xsl:when>
          <xsl:when test="$named-mode and not(@linkend) and @xlink:role eq $olink-role">
            <!-- This role names a document; it never falls back to relative path resolution. -->
            <xsl:if test="not(@localinfo or @type)">
              <xsl:variable name="href" select="g:simple-href(.)"/>
              <xsl:sequence select="g:named-reference(
                ., substring-before($href, '#'), substring-after($href, '#'), $names
              )"/>
            </xsl:if>
          </xsl:when>
          <xsl:when test="exists($local)">
            <xsl:sequence select="map {'node': ., 'target': $local}"/>
          </xsl:when>
          <xsl:when test="exists($source-path)">
            <xsl:variable name="link" select="."/>
            <xsl:sequence select="g:cross-reference($link, $source-path) ! map:put(., 'node', $link)"/>
          </xsl:when>
        </xsl:choose>
      </xsl:for-each>
    </xsl:variable>
    <xsl:sequence select="$links"/>
  </xsl:function>

  <xsl:function name="g:resolution" as="map(*)">
    <xsl:param name="link" as="map(*)"/>
    <xsl:param name="document" as="document-node()"/>
    <xsl:param name="corpus" as="map(xs:string, document-node())"/>
    <xsl:variable name="path" select="$link?target-path"/>
    <xsl:variable name="name" select="$link?target-document"/>
    <xsl:variable name="target-document" select="if (exists($path)) then $corpus($path)
      else if (exists($name)) then () else $document"/>
    <xsl:variable name="matches" select="if (exists($target-document))
      then count(key('anchors', $link?target, $target-document)) else 0"/>
    <xsl:sequence select="map {
      'matches': $matches,
      'state': if (exists($name) and empty($path)) then 'unmapped-document-name'
        else if (empty($target-document)) then 'unlisted-document'
        else if ($matches eq 0) then 'missing-target'
        else if ($matches gt 1) then 'ambiguous-target' else 'resolved'
    }"/>
  </xsl:function>

  <xsl:function name="g:audit" as="map(*)">
    <xsl:param name="document" as="document-node()"/>
    <xsl:param name="corpus" as="map(xs:string, document-node())"/>
    <xsl:param name="source-path" as="xs:string?"/>
    <xsl:param name="names" as="map(xs:string, xs:string)"/>
    <xsl:variable name="anchors" select="$document//db:*[@xml:id]"/>
    <xsl:variable name="links" select="g:links($document, $source-path, $names)"/>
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
        <xsl:variable name="node" select="?node"/>
        <xsl:variable name="target" select="?target"/>
        <xsl:variable name="path" select="?target-path"/>
        <xsl:variable name="name" select="?target-document"/>
        <xsl:variable name="resolution" select="g:resolution(., $document, $corpus)"/>
        <xsl:if test="$resolution?state ne 'resolved'">
          <xsl:variable name="finding" select="map {
            'code': $resolution?state,
            'target': $target, 'source': $node/ancestor-or-self::db:*[@xml:id][1]/@xml:id ! string(.)
          }"/>
          <xsl:variable name="with-path" select="if (exists($path))
            then map:put($finding, 'target-path', $path) else $finding"/>
          <xsl:sequence select="g:locate(if (exists($name))
            then map:put($with-path, 'target-document', $name) else $with-path, $node)"/>
        </xsl:if>
      </xsl:for-each>
      <!-- An explicit endterm supplies local text, not a second navigation destination. -->
      <xsl:for-each select="$document//db:xref[@endterm] | $document//db:biblioref[@endterm] |
                            $document//db:link[@linkend and @endterm and not(@xlink:href)]
                              [not(*) and normalize-space(.) eq '']">
        <xsl:variable name="label" select="normalize-space(@endterm)"/>
        <xsl:variable name="matches" select="count(key('anchors', $label, $document))"/>
        <xsl:if test="$matches ne 1">
          <xsl:sequence select="g:locate(map {
            'code': if ($matches eq 0) then 'missing-label' else 'ambiguous-label',
            'target': $label, 'source': ancestor-or-self::db:*[@xml:id][1]/@xml:id ! string(.)
          }, .)"/>
        </xsl:if>
      </xsl:for-each>
      <xsl:sequence select="$document//db:callout[@arearefs] ! g:callout-findings(., $document)"/>
      <!-- Repeated callout marks resolve to a co, not to its prose explanation. -->
      <xsl:for-each select="$document//db:coref[@linkend]">
        <xsl:variable name="target" select="normalize-space(@linkend)"/>
        <xsl:variable name="matches" select="key('anchors', $target, $document)"/>
        <xsl:variable name="code" as="xs:string?" select="
          g:typed-idref-code($matches, xs:QName('db:co'), 'callout-marker')"/>
        <xsl:if test="exists($code)">
          <xsl:sequence select="g:locate(map {
            'code': $code, 'target': $target,
            'source': ancestor-or-self::db:*[@xml:id][1]/@xml:id ! string(.)
          }, .)"/>
        </xsl:if>
      </xsl:for-each>
      <!-- Footnote marks are typed local references, even in a corpus. -->
      <xsl:for-each select="$document//db:footnoteref[@linkend]">
        <xsl:variable name="target" select="normalize-space(@linkend)"/>
        <xsl:variable name="matches" select="key('anchors', $target, $document)"/>
        <xsl:variable name="code" as="xs:string?" select="
          g:typed-idref-code($matches, xs:QName('db:footnote'), 'footnote')"/>
        <xsl:if test="exists($code)">
          <xsl:sequence select="g:locate(map {
            'code': $code, 'target': $target,
            'source': ancestor-or-self::db:*[@xml:id][1]/@xml:id ! string(.)
          }, .)"/>
        </xsl:if>
      </xsl:for-each>
      <xsl:sequence select="(g:index-range-findings($document), g:index-zone-findings($document))"/>
      <!-- Both inline terms and glossary cross-references require a glossary entry. -->
      <xsl:for-each select="$document//db:glosssee[@otherterm] |
                            $document//db:glossseealso[@otherterm] |
                            $document//db:firstterm[@linkend] |
                            $document//db:glossterm[@linkend]">
        <xsl:variable name="target" select="normalize-space(if (self::db:glosssee or self::db:glossseealso)
          then @otherterm else @linkend)"/>
        <xsl:variable name="matches" select="key('anchors', $target, $document)"/>
        <xsl:variable name="code" as="xs:string?" select="
          g:typed-idref-code($matches, xs:QName('db:glossentry'), 'glossary-target')"/>
        <xsl:if test="exists($code)">
          <xsl:sequence select="g:locate(map {
            'code': $code, 'target': $target,
            'source': ancestor-or-self::db:*[@xml:id][1]/@xml:id ! string(.)
          }, .)"/>
        </xsl:if>
      </xsl:for-each>
      <!-- Synopsis references target one local command synopsis fragment. -->
      <xsl:for-each select="$document//db:synopfragmentref[@linkend]">
        <xsl:variable name="target" select="normalize-space(@linkend)"/>
        <xsl:variable name="matches" select="key('anchors', $target, $document)"/>
        <xsl:variable name="code" as="xs:string?" select="
          g:typed-idref-code($matches, xs:QName('db:synopfragment'), 'synopsis-fragment')"/>
        <xsl:if test="exists($code)">
          <xsl:sequence select="g:locate(map {
            'code': $code, 'target': $target,
            'source': ancestor-or-self::db:*[@xml:id][1]/@xml:id ! string(.)
          }, .)"/>
        </xsl:if>
      </xsl:for-each>
      <!-- Bibliographic IDREFs target one typed entry in the same document. -->
      <xsl:for-each select="$document//db:biblioref[@linkend]">
        <xsl:variable name="target" select="normalize-space(@linkend)"/>
        <xsl:variable name="matches" select="key('anchors', $target, $document)"/>
        <xsl:variable name="code" as="xs:string?" select="
          g:typed-idref-code($matches, (xs:QName('db:biblioentry'), xs:QName('db:bibliomixed')), 'bibliography-target')"/>
        <xsl:if test="exists($code)">
          <xsl:sequence select="g:locate(map {
            'code': $code, 'target': $target,
            'source': ancestor-or-self::db:*[@xml:id][1]/@xml:id ! string(.)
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
      [$finding?code, $finding?target, $finding?source, $finding?target-path, $finding?target-document],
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

  <xsl:function name="g:location-key" as="xs:string?">
    <xsl:param name="finding" as="map(*)"/>
    <xsl:sequence select="if (exists($finding?locations)) then serialize(
      [g:identity($finding), $finding?locations], map {'method':'json'}) else ()"/>
  </xsl:function>

  <xsl:function name="g:mark" as="map(*)*">
    <xsl:param name="findings" as="map(*)*"/>
    <xsl:param name="other" as="map(*)*"/>
    <!-- Match exact observed paths before consuming remaining equivalent
         occurrences. Location is a preference, not identity: shifted paths
         still match by semantic signature. Never deduplicate repeated marks. -->
    <xsl:variable name="locations" as="map(xs:string, xs:integer)">
      <xsl:map>
        <xsl:for-each-group select="$other[exists(?locations)]" group-by="g:location-key(.)">
          <xsl:map-entry key="current-grouping-key()" select="count(current-group())"/>
        </xsl:for-each-group>
      </xsl:map>
    </xsl:variable>
    <xsl:variable name="exact" as="map(*)*">
      <xsl:iterate select="$findings">
        <xsl:param name="seen" as="map(xs:string, xs:integer)" select="map {}"/>
        <xsl:variable name="key" select="g:location-key(.)"/>
        <xsl:variable name="index" select="if (exists($key)) then ($seen($key),0)[1]+1 else 0"/>
        <xsl:sequence select="map {'finding': ., 'matched': if (exists($key)) then $index le ($locations($key),0)[1] else false()}"/>
        <xsl:next-iteration>
          <xsl:with-param name="seen" select="if (exists($key)) then map:put($seen,$key,$index) else $seen"/>
        </xsl:next-iteration>
      </xsl:iterate>
    </xsl:variable>
    <xsl:variable name="total" select="g:counts($other)"/>
    <xsl:variable name="used" select="g:counts($exact[?matched]?finding)"/>
    <xsl:iterate select="$exact">
      <xsl:param name="seen" as="map(xs:string, xs:integer)" select="map {}"/>
      <xsl:variable name="identity" select="g:identity(?finding)"/>
      <xsl:variable name="index" select="($seen($identity),0)[1] + (if (?matched) then 0 else 1)"/>
      <xsl:sequence select="map {
        'finding': ?finding, 'matched': ?matched or $index le (($total($identity),0)[1] - ($used($identity),0)[1])
      }"/>
      <xsl:next-iteration>
        <xsl:with-param name="seen" select="map:put($seen,$identity,$index)"/>
      </xsl:next-iteration>
    </xsl:iterate>
  </xsl:function>

  <xsl:function name="g:compare" as="map(*)">
    <xsl:param name="old" as="map(*)*"/>
    <xsl:param name="new" as="map(*)*"/>
    <xsl:variable name="old-duplicate-counts" as="map(xs:string, xs:integer)">
      <xsl:map>
        <xsl:for-each select="$old[?code eq 'duplicate-anchor']">
          <xsl:map-entry key="?target" select="?count"/>
        </xsl:for-each>
      </xsl:map>
    </xsl:variable>
    <xsl:variable name="marked" as="map(*)*">
      <xsl:for-each select="g:mark($new, $old)">
        <xsl:variable name="f" select="?finding"/>
        <xsl:variable name="old-count" select="
          if ($f?code eq 'duplicate-anchor') then $old-duplicate-counts($f?target) else ()"/>
        <xsl:variable name="worse" select="$f?code eq 'duplicate-anchor' and $f?count gt $old-count"/>
        <xsl:variable name="marked" select="map:put(., 'introduced', not(?matched) or $worse)"/>
        <xsl:sequence select="if ($include-baseline-state) then
          map:put($marked, 'finding', map:put($f, 'baseline-state',
            if (not(?matched)) then 'new'
            else if ($f?code eq 'duplicate-anchor' and $f?count ne $old-count) then 'updated'
            else 'unchanged'))
          else $marked"/>
      </xsl:for-each>
    </xsl:variable>
    <xsl:sequence select="map {
      'format': $report-format, 'kind': 'comparison',
      'introduced': array { $marked[?introduced]?finding },
      'persisting': array { $marked[not(?introduced)]?finding },
      'resolved': array { g:mark($old, $new)[not(?matched)]?finding }
    }"/>
  </xsl:function>

  <!-- All graph vertices are manifest paths. Unresolved links are evidence,
       never traversable edges. The existing input bound limits graph to 32 nodes. -->
  <xsl:function name="g:inventory" as="map(*)*">
    <xsl:param name="documents" as="map(xs:string, document-node())"/>
    <xsl:param name="names" as="map(xs:string, xs:string)"/>
    <xsl:for-each select="sort(map:keys($documents))">
      <xsl:variable name="source" select="."/>
      <xsl:variable name="document" select="$documents($source)"/>
      <xsl:for-each select="g:links($document, $source, $names)">
        <xsl:variable name="link" select="."/>
        <xsl:variable name="resolution" select="g:resolution($link, $document, $documents)"/>
        <xsl:sequence select="map {
          'source-path': $source,
          'source-anchor': ($link?node/ancestor-or-self::db:*[@xml:id][1]/@xml:id ! string(.), '')[1],
          'location': path($link?node),
          'target-path': if (exists($link?target-document)) then $link?target-path
            else ($link?target-path, $source)[1],
          'target-document': $link?target-document,
          'target': $link?target, 'state': $resolution?state, 'matches': $resolution?matches
        }"/>
      </xsl:for-each>
    </xsl:for-each>
  </xsl:function>

  <xsl:function name="g:adjacency" as="map(xs:string, xs:string*)">
    <xsl:param name="vertices" as="xs:string*"/>
    <xsl:param name="references" as="map(*)*"/>
    <xsl:param name="reverse" as="xs:boolean"/>
    <!-- Partition resolved inter-document references once by endpoint, rather
         than filtering the full occurrence sequence for each vertex. Keep
         the inventory unchanged; only adjacency deduplicates neighbors. -->
    <xsl:variable name="edges" select="$references[?state eq 'resolved' and ?source-path ne ?target-path]"/>
    <xsl:variable name="by-vertex" as="map(xs:string, xs:string*)">
      <xsl:map>
        <xsl:for-each-group select="$edges"
          group-by="if ($reverse) then ?target-path else ?source-path">
          <xsl:map-entry key="current-grouping-key()" select="sort(distinct-values(
            if ($reverse) then current-group()?source-path else current-group()?target-path
          ))"/>
        </xsl:for-each-group>
      </xsl:map>
    </xsl:variable>
    <xsl:map>
      <xsl:for-each select="$vertices">
        <xsl:map-entry key="." select="map:get($by-vertex, .)"/>
      </xsl:for-each>
    </xsl:map>
  </xsl:function>

  <!-- Breadth-first discovery with one canonical shortest path per vertex.
       Each frontier in discovery order is expanded in lexical neighbor order. -->
  <xsl:function name="g:bfs" as="map(xs:string, array(xs:string))">
    <xsl:param name="adjacency" as="map(xs:string, xs:string*)"/>
    <xsl:param name="frontier" as="xs:string*"/>
    <xsl:param name="seen" as="map(xs:string, array(xs:string))"/>
    <xsl:choose>
      <xsl:when test="empty($frontier)">
        <xsl:sequence select="$seen"/>
      </xsl:when>
      <xsl:otherwise>
        <xsl:variable name="next" as="map(*)" select="fold-left(
          $adjacency($frontier[1])[not(map:contains($seen, .))],
          map {'paths': $seen, 'queue': tail($frontier)},
          function($state, $v) {
            map {'paths': map:put($state?paths, $v, array { $seen($frontier[1])?*, $v }),
                 'queue': ($state?queue, $v)}
          })"/>
        <xsl:sequence select="g:bfs($adjacency, $next?queue, $next?paths)"/>
      </xsl:otherwise>
    </xsl:choose>
  </xsl:function>

  <xsl:function name="g:paths" as="map(xs:string, array(xs:string))">
    <xsl:param name="adjacency" as="map(xs:string, xs:string*)"/>
    <xsl:param name="start" as="xs:string"/>
    <xsl:sequence select="g:bfs($adjacency, $start, map { $start : [$start] })"/>
  </xsl:function>

  <xsl:function name="g:graph" as="map(*)">
    <xsl:param name="documents" as="map(xs:string, document-node())"/>
    <xsl:param name="names" as="map(xs:string, xs:string)"/>
    <xsl:variable name="vertices" select="sort(map:keys($documents))"/>
    <xsl:variable name="references" select="g:inventory($documents, $names)"/>
    <xsl:variable name="forward" select="g:adjacency($vertices, $references, false())"/>
    <xsl:variable name="reverse" select="g:adjacency($vertices, $references, true())"/>
    <xsl:variable name="reach" as="map(*)" select="map:merge(
      $vertices ! map:entry(., g:paths($forward, .)))"/>
    <xsl:variable name="impact" as="map(*)" select="map:merge(
      $vertices ! map:entry(., g:paths($reverse, .)))"/>
    <xsl:variable name="nodes" as="map(*)*">
      <xsl:for-each select="$vertices">
        <xsl:variable name="v" select="."/>
        <xsl:sequence select="map {
          'path': $v,
          'anchors': count($documents($v)//db:*[@xml:id]),
          'dependencies': array { $forward($v) },
          'dependents': array { $reverse($v) },
          'transitive-dependencies': array { sort(map:keys($reach($v))[. ne $v]) },
          'impact': array {
            for $dependent in sort(map:keys($impact($v))[. ne $v])
            return map {'path': $dependent, 'distance': array:size($impact($v)($dependent)) - 1,
              'witness': array { reverse($impact($v)($dependent)?*) }}
          }
        }"/>
      </xsl:for-each>
    </xsl:variable>
    <xsl:variable name="cycles" as="array(xs:string)*">
      <xsl:for-each select="$vertices">
        <xsl:variable name="v" select="."/>
        <xsl:variable name="members" select="sort(map:keys($reach($v))[map:contains($reach(.), $v)])"/>
        <xsl:if test="count($members) gt 1 and $members[1] eq $v">
          <xsl:sequence select="array { $members }"/>
        </xsl:if>
      </xsl:for-each>
    </xsl:variable>
    <xsl:sequence select="map {
      'format': 1, 'kind': 'document-dependency-graph',
      'documents': array {$nodes},
      'cyclic-components': array {$cycles},
      'references': array {$references}
    }"/>
  </xsl:function>

  <!-- Compare semantic anchor inventories, not physical element offsets.
       Reordering markup without changing an identifier or kind is not an anchor change. -->
  <xsl:function name="g:anchor-inventory" as="map(*)*">
    <xsl:param name="documents" as="map(xs:string, document-node())"/>
    <xsl:for-each select="sort(map:keys($documents))">
      <xsl:variable name="source" select="."/>
      <xsl:for-each-group select="$documents($source)//db:*[@xml:id]" group-by="string(@xml:id)">
        <xsl:sort select="current-grouping-key()"/>
        <xsl:sequence select="map {
          'path': $source, 'id': current-grouping-key(),
          'kinds': array {sort(current-group() ! local-name(.))},
          'locations': array {current-group() ! path(.)}
        }"/>
      </xsl:for-each-group>
    </xsl:for-each>
  </xsl:function>

  <xsl:function name="g:anchor-key" as="xs:string">
    <xsl:param name="entry" as="map(*)"/>
    <xsl:sequence select="serialize([$entry?path, $entry?id], map {'method':'json'})"/>
  </xsl:function>

  <xsl:function name="g:reference-key" as="xs:string">
    <xsl:param name="reference" as="map(*)"/>
    <!-- Identity deliberately ignores XPath, but tracks resolution and cardinality. -->
    <xsl:sequence select="serialize([$reference?source-path, $reference?source-anchor,
      $reference?target-path, $reference?target-document, $reference?target,
      $reference?state, $reference?matches], map {'method':'json'})"/>
  </xsl:function>

  <xsl:function name="g:reference-groups" as="map(xs:string, map(*))">
    <xsl:param name="references" as="map(*)*"/>
    <xsl:map>
      <xsl:for-each-group select="$references" group-by="g:reference-key(.)">
        <xsl:variable name="first" select="current-group()[1]"/>
        <xsl:map-entry key="current-grouping-key()" select="map:merge((
          map:remove($first, 'location'),
          map {'count': count(current-group()), 'locations': array {current-group()?location}}
        ))"/>
      </xsl:for-each-group>
    </xsl:map>
  </xsl:function>

  <xsl:function name="g:graph-delta" as="map(*)">
    <xsl:param name="old" as="map(xs:string, document-node())"/>
    <xsl:param name="new" as="map(xs:string, document-node())"/>
    <xsl:param name="old-names" as="map(xs:string, xs:string)"/>
    <xsl:param name="new-names" as="map(xs:string, xs:string)"/>
    <xsl:variable name="previous" select="g:graph($old, $old-names)"/>
    <xsl:variable name="current" select="g:graph($new, $new-names)"/>
    <xsl:variable name="old-anchors" select="map:merge(
      g:anchor-inventory($old) ! map:entry(g:anchor-key(.), .))"/>
    <xsl:variable name="new-anchors" select="map:merge(
      g:anchor-inventory($new) ! map:entry(g:anchor-key(.), .))"/>
    <xsl:variable name="anchors" as="map(*)*">
      <xsl:for-each select="sort(distinct-values((map:keys($old-anchors), map:keys($new-anchors))))">
        <xsl:variable name="before" select="$old-anchors(.)"/>
        <xsl:variable name="after" select="$new-anchors(.)"/>
        <xsl:if test="not(deep-equal($before?kinds, $after?kinds))">
          <xsl:sequence select="map {
            'path': ($before?path, $after?path)[1], 'id': ($before?id, $after?id)[1],
            'state': if (empty($before)) then 'added' else if (empty($after)) then 'removed' else 'changed',
            'before': $before, 'after': $after
          }"/>
        </xsl:if>
      </xsl:for-each>
    </xsl:variable>
    <xsl:variable name="old-refs" select="g:reference-groups($previous?references?*)"/>
    <xsl:variable name="new-refs" select="g:reference-groups($current?references?*)"/>
    <xsl:variable name="references" as="map(*)*">
      <xsl:for-each select="sort(distinct-values((map:keys($old-refs), map:keys($new-refs))))">
        <xsl:variable name="before" select="$old-refs(.)"/>
        <xsl:variable name="after" select="$new-refs(.)"/>
        <xsl:variable name="delta" select="($after?count, 0)[1] - ($before?count, 0)[1]"/>
        <xsl:if test="$delta ne 0">
          <xsl:sequence select="map {
            'source-path': ($before?source-path, $after?source-path)[1],
            'count-delta': $delta, 'before': $before, 'after': $after
          }"/>
        </xsl:if>
      </xsl:for-each>
    </xsl:variable>
    <xsl:variable name="vertices" select="sort(distinct-values((map:keys($old), map:keys($new))))"/>
    <xsl:variable name="previous-nodes" select="map:merge($previous?documents?* ! map:entry(?path, .))"/>
    <xsl:variable name="current-nodes" select="map:merge($current?documents?* ! map:entry(?path, .))"/>
    <xsl:variable name="dependencies" as="map(*)*">
      <xsl:for-each select="$vertices">
        <xsl:variable name="v" select="."/>
        <xsl:variable name="before" select="$previous-nodes($v)?dependencies?*"/>
        <xsl:variable name="after" select="$current-nodes($v)?dependencies?*"/>
        <xsl:if test="not(deep-equal($before, $after)) or map:contains($old, $v) ne map:contains($new, $v)">
          <xsl:sequence select="map {
            'path': $v,
            'state': if (not(map:contains($old, $v))) then 'added'
              else if (not(map:contains($new, $v))) then 'removed' else 'retained',
            'added-dependencies': array {$after[not(. = $before)]},
            'removed-dependencies': array {$before[not(. = $after)]}
          }"/>
        </xsl:if>
      </xsl:for-each>
    </xsl:variable>
    <xsl:variable name="changed" select="sort(distinct-values((
      $anchors?path, $references?source-path, $dependencies?path)))"/>
    <xsl:variable name="review" as="map(*)*">
      <xsl:for-each select="$changed">
        <xsl:variable name="v" select="."/>
        <xsl:sequence select="map {
          'path': $v,
          'anchor-changes': count($anchors[?path eq $v]),
          'reference-changes': count($references[?source-path eq $v]),
          'dependency-change': exists($dependencies[?path eq $v]),
          'baseline-impact': array {$previous-nodes($v)?impact?*},
          'current-impact': array {$current-nodes($v)?impact?*}
        }"/>
      </xsl:for-each>
    </xsl:variable>
    <xsl:sequence select="map {
      'format': 1, 'kind': 'document-dependency-comparison',
      'anchor-changes': array {$anchors}, 'reference-changes': array {$references},
      'dependency-changes': array {$dependencies}, 'review-plan': array {$review},
      'baseline-cyclic-components': $previous?cyclic-components,
      'current-cyclic-components': $current?cyclic-components
    }"/>
  </xsl:function>

  <xsl:template name="compare-dependency-graphs">
    <xsl:sequence select="g:graph-delta($baseline-corpus, $corpus,
      $baseline-document-names, $document-names)"/>
  </xsl:template>

  <!-- Conservative review scope includes attempted links to listed documents,
       not just uniquely resolved anchors. A missing anchor may be fixed by
       the very revision being reviewed, so resolved-only traversal can miss it. -->
  <xsl:function name="g:review-scope" as="map(*)">
    <xsl:param name="documents" as="map(xs:string, document-node())"/>
    <xsl:param name="names" as="map(xs:string, xs:string)"/>
    <xsl:param name="seeds" as="xs:string*"/>
    <xsl:variable name="vertices" select="sort(map:keys($documents))"/>
    <xsl:choose>
      <xsl:when test="empty($seeds) or count($seeds) ne count(distinct-values($seeds))
        or not(every $seed in $seeds satisfies map:contains($documents,$seed))">
        <xsl:sequence select="map {'kind':'invalid-review-scope','reason':'review paths must be distinct listed documents'}"/>
      </xsl:when>
      <xsl:otherwise>
        <xsl:variable name="references" select="g:inventory($documents,$names)"/>
        <xsl:variable name="links" select="$references[?source-path ne ?target-path and ?target-path = $vertices]"/>
        <xsl:variable name="reverse" as="map(xs:string,xs:string*)">
          <xsl:map>
            <xsl:for-each select="$vertices">
              <xsl:variable name="v" select="."/>
              <xsl:map-entry key="$v" select="sort(distinct-values($links[?target-path eq $v]?source-path))"/>
            </xsl:for-each>
          </xsl:map>
        </xsl:variable>
        <xsl:variable name="resolved" select="g:adjacency($vertices,$references,true())"/>
        <xsl:variable name="paths" as="map(*)" select="map:merge(
          $seeds ! map:entry(., g:paths($reverse,.)))"/>
        <xsl:variable name="confirmed" as="map(*)" select="map:merge(
          $seeds ! map:entry(., g:paths($resolved,.)))"/>
        <xsl:variable name="affected" as="map(*)*">
          <xsl:for-each select="sort(distinct-values($seeds ! map:keys($paths(.))))">
            <xsl:variable name="v" select="."/>
            <xsl:variable name="witnesses" as="map(*)*">
              <xsl:for-each select="sort($seeds)[map:contains($paths(.),$v)]">
                <xsl:variable name="seed" select="."/>
                <!-- Prefer a wholly resolved witness, even when a shorter
                     attempted-only path exists, and label both reachability forms. -->
                <xsl:variable name="resolved-path" select="$confirmed($seed)($v)"/>
                <xsl:variable name="path" select="reverse((($resolved-path,$paths($seed)($v))[1])?*)"/>
                <xsl:variable name="edges" as="map(*)*">
                  <xsl:for-each select="1 to (count($path)-1)">
                    <xsl:variable name="i" select="."/>
                    <xsl:variable name="rows" select="$links[?source-path eq $path[$i] and ?target-path eq $path[$i+1]]"/>
                    <xsl:sequence select="map {
                      'source':$path[$i], 'target':$path[$i+1],
                      'resolved':count($rows[?state eq 'resolved']),
                      'unresolved':count($rows[?state ne 'resolved']),
                      'states':array{sort(distinct-values($rows?state))}
                    }"/>
                  </xsl:for-each>
                </xsl:variable>
                <xsl:sequence select="map {
                  'changed-path':$seed, 'kind':if ($v eq $seed) then 'changed'
                    else if (exists($resolved-path)) then 'resolved-reachable' else 'attempted-only-reachable',
                  'distance':count($path)-1, 'witness':array{$path}, 'edges':array{$edges}
                }"/>
              </xsl:for-each>
            </xsl:variable>
            <xsl:sequence select="map {'path':$v,'witnesses':array{$witnesses}}"/>
          </xsl:for-each>
        </xsl:variable>
        <xsl:sequence select="map {'format':1,'kind':'conservative-review-scope',
          'changed-paths':array{sort($seeds)},'review-documents':array{$affected},
          'outside-scope':array{$vertices[not(. = $affected?path)]},
          'selected-audit':array{for $item in $affected return
            map {'path':$item?path,
              'report':g:audit($documents($item?path),$documents,$item?path,$names)}}}"/>
      </xsl:otherwise>
    </xsl:choose>
  </xsl:function>

  <xsl:template name="review-scope">
    <xsl:sequence select="g:review-scope($corpus,$document-names,parse-json($review-paths-json)?*)"/>
  </xsl:template>


  <!-- A separate read-only diagnostic, not a replacement for actual references. -->
  <xsl:template name="dependency-reachability-cover">
    <xsl:variable name="graph" select="g:graph($corpus, $document-names)"/>
    <xsl:choose>
      <xsl:when test="array:size($graph?cyclic-components) gt 0">
        <xsl:sequence select="map {'format':1,'kind':'document-reachability-cover',
          'applicable':false(),'cyclic-components':$graph?cyclic-components}"/>
      </xsl:when>
      <xsl:otherwise>
        <xsl:variable name="nodes" select="map:merge($graph?documents?* ! map:entry(?path,.))"/>
        <xsl:variable name="edges" as="map(*)*">
          <xsl:for-each select="$graph?documents?*">
            <xsl:variable name="u" select="?path"/>
            <xsl:variable name="covered" select="distinct-values(
              ?dependencies?* ! $nodes(.)?transitive-dependencies?*)"/>
            <xsl:for-each select="?dependencies?*">
              <xsl:sequence select="map {'source':$u,'target':.,
                'redundant':. = $covered}"/>
            </xsl:for-each>
          </xsl:for-each>
        </xsl:variable>
        <xsl:sequence select="map {'format':1,'kind':'document-reachability-cover',
          'applicable':true(),'documents':array{$graph?documents?*?path},
          'retained':array{$edges[not(?redundant)] ! map:remove(.,'redundant')},
          'omitted':array{$edges[?redundant] ! map:remove(.,'redundant')}}"/>
      </xsl:otherwise>
    </xsl:choose>
  </xsl:template>


  <!-- Condense mutually reachable documents before scheduling reviews.
       Edges point from a dependent to its prerequisite; each wave contains
       only components whose prerequisites are in strictly earlier waves. -->
  <xsl:function name="g:component-waves" as="map(*)*">
    <xsl:param name="deps" as="map(xs:string, xs:string*)"/>
    <xsl:param name="remaining" as="xs:string*"/>
    <xsl:param name="index" as="xs:integer"/>
    <xsl:if test="exists($remaining)">
      <xsl:variable name="ready" select="$remaining[not($deps(.) = $remaining)]"/>
      <xsl:if test="empty($ready)">
        <xsl:sequence select="error(QName('urn:gutter','invalid-condensation'), 'component graph is not acyclic')"/>
      </xsl:if>
      <xsl:sequence select="map {'wave':$index,'components':array{$ready}}"/>
      <xsl:sequence select="g:component-waves($deps,$remaining[not(. = $ready)],$index+1)"/>
    </xsl:if>
  </xsl:function>


  <!-- Reconstruct the same first lexicographic shortest forward witness
       using a single reverse-root distance map. Reversing a chosen reverse
       witness would not preserve the original forward tie order. -->
  <xsl:function name="g:path-to-root" as="array(xs:string)?">
    <xsl:param name="adj" as="map(xs:string,xs:string*)"/>
    <xsl:param name="distances" as="map(xs:string,array(xs:string))"/>
    <xsl:param name="v" as="xs:string"/>
    <xsl:param name="root" as="xs:string"/>
    <xsl:choose>
      <xsl:when test="$v eq $root">
        <xsl:sequence select="[$root]"/>
      </xsl:when>
      <xsl:when test="map:contains($distances,$v)">
        <xsl:variable name="distance" select="array:size($distances($v))"/>
        <xsl:variable name="next" select="$adj($v)[
          if (map:contains($distances,.)) then array:size($distances(.)) eq $distance - 1
          else false()][1]"/>
        <xsl:if test="exists($next)">
          <xsl:variable name="tail" select="g:path-to-root($adj,$distances,$next,$root)"/>
          <xsl:if test="exists($tail)">
            <xsl:sequence select="array{$v,$tail?*}"/>
          </xsl:if>
        </xsl:if>
      </xsl:when>
    </xsl:choose>
  </xsl:function>

  <!-- A component's membership is justified by a pair of actual directed
       paths between its representative and every other member. The internal
       graph is restricted to the component; cross-component edges cannot serve
       as evidence. -->
  <xsl:function name="g:component-certificate" as="map(*)">
    <xsl:param name="graph" as="map(*)"/>
    <xsl:param name="members" as="xs:string*"/>
    <xsl:variable name="root" select="$members[1]"/>
    <xsl:variable name="nodes" select="$graph?documents?*[?path = $members]"/>
    <xsl:variable name="adj" as="map(xs:string,xs:string*)">
      <xsl:map>
        <xsl:for-each select="$nodes">
          <xsl:map-entry key="?path" select="?dependencies?*[. = $members]"/>
        </xsl:for-each>
      </xsl:map>
    </xsl:variable>
    <xsl:variable name="from-root" select="g:paths($adj,$root)"/>
    <xsl:variable name="reverse" as="map(xs:string,xs:string*)">
      <xsl:map>
        <xsl:for-each select="$members">
          <xsl:variable name="v" select="."/>
          <xsl:map-entry key="$v" select="$members[$v = $adj(.)]"/>
        </xsl:for-each>
      </xsl:map>
    </xsl:variable>
    <xsl:variable name="distances" select="g:paths($reverse,$root)"/>
    <xsl:variable name="proof" as="map(*)*">
      <xsl:for-each select="tail($members)">
        <xsl:variable name="v" select="."/>
        <xsl:variable name="to-root" select="g:path-to-root($adj,$distances,$v,$root)"/>
        <xsl:if test="not(map:contains($from-root,$v)) or empty($to-root)">
          <xsl:sequence select="error(QName('urn:gutter','invalid-component'),'reported members are not mutually reachable')"/>
        </xsl:if>
        <xsl:sequence select="map {'member':$v,'from-root':$from-root($v),'to-root':$to-root}"/>
      </xsl:for-each>
    </xsl:variable>
    <xsl:variable name="edges" as="map(*)*">
      <xsl:for-each select="$members">
        <xsl:variable name="u" select="."/>
        <xsl:for-each select="$adj($u)">
          <xsl:variable name="v" select="."/>
          <xsl:sequence select="map {'source':$u,'target':$v,
            'resolved-references':count($graph?references?*[?state eq 'resolved' and ?source-path eq $u and ?target-path eq $v])}"/>
        </xsl:for-each>
      </xsl:for-each>
    </xsl:variable>
    <xsl:sequence select="map {'root':$root,'mutual-paths':array{$proof},'internal-edges':array{$edges}}"/>
  </xsl:function>

  <xsl:function name="g:component-plan" as="map(*)">
    <xsl:param name="graph" as="map(*)"/>
    <xsl:variable name="nodes" select="$graph?documents?*"/>
    <xsl:variable name="vertices" select="$nodes?path"/>
    <xsl:variable name="cycles" select="$graph?cyclic-components?*"/>
    <xsl:variable name="groups" as="array(xs:string)*"
      select="($cycles, $vertices[not(. = $cycles?*)] ! array{.})"/>
    <xsl:variable name="members" as="map(xs:string, array(xs:string))"
      select="map:merge($groups ! map:entry(.?1,.))"/>
    <xsl:variable name="component" as="map(xs:string,xs:string)">
      <xsl:map>
        <xsl:for-each select="$groups">
          <xsl:variable name="id" select=".?1"/>
          <xsl:for-each select=".?*">
            <xsl:map-entry key="." select="$id"/>
          </xsl:for-each>
        </xsl:for-each>
      </xsl:map>
    </xsl:variable>
    <xsl:variable name="ids" select="sort(map:keys($members))"/>
    <xsl:variable name="deps" as="map(xs:string,xs:string*)">
      <xsl:map>
        <xsl:for-each select="$ids">
          <xsl:variable name="id" select="."/>
          <xsl:map-entry key="$id" select="sort(distinct-values(
            $nodes[?path = $members($id)?*]?dependencies?* ! $component(.)))[. ne $id]"/>
        </xsl:for-each>
      </xsl:map>
    </xsl:variable>
    <xsl:variable name="edges" as="map(*)*">
      <xsl:for-each select="$ids">
        <xsl:variable name="source" select="."/>
        <xsl:for-each select="$deps($source)">
          <xsl:variable name="target" select="."/>
          <xsl:variable name="witnesses" as="map(*)*">
            <xsl:for-each select="$members($source)?*">
              <xsl:variable name="u" select="."/>
              <xsl:for-each select="$nodes[?path eq $u]?dependencies?*[. = $members($target)?*]">
                <xsl:variable name="v" select="."/>
                <xsl:sequence select="map {'source':$u,'target':$v,
                  'resolved-references':count($graph?references?*[?state eq 'resolved' and ?source-path eq $u and ?target-path eq $v])}"/>
              </xsl:for-each>
            </xsl:for-each>
          </xsl:variable>
          <xsl:sequence select="map {'source':$source,'target':$target,'witnesses':array{$witnesses}}"/>
        </xsl:for-each>
      </xsl:for-each>
    </xsl:variable>
    <xsl:sequence select="map {'format':1,'kind':'document-component-plan',
      'components':array{for $id in $ids return map {'id':$id,'members':$members($id),
        'cyclic':array:size($members($id)) gt 1,'dependencies':array{$deps($id)},
        'certificate':g:component-certificate($graph,$members($id)?*)}},
      'edges':array{$edges},'waves':array{g:component-waves($deps,$ids,1)},
      'reachability-cover':g:component-cover($deps,$ids)}"/>
  </xsl:function>


  <!-- A DAG component edge is redundant exactly when another immediate
       dependency reaches the same target. Preserve a path in the reduced DAG
       for each removed diagnostic edge; actual DocBook links remain untouched. -->
  <xsl:function name="g:component-cover" as="map(*)">
    <xsl:param name="deps" as="map(xs:string,xs:string*)"/>
    <xsl:param name="ids" as="xs:string*"/>
    <xsl:variable name="reach" select="map:merge($ids ! map:entry(.,g:paths($deps,.)))"/>
    <xsl:variable name="cover" as="map(xs:string,xs:string*)">
      <xsl:map>
        <xsl:for-each select="$ids">
          <xsl:variable name="u" select="."/>
          <xsl:map-entry key="$u" select="$deps($u)[not(. = (
            for $v in $deps($u) return map:keys($reach($v))[. ne $v]
          ))]"/>
        </xsl:for-each>
      </xsl:map>
    </xsl:variable>
    <xsl:variable name="retained" as="map(*)*">
      <xsl:for-each select="$ids">
        <xsl:variable name="u" select="."/>
        <xsl:for-each select="$cover($u)">
          <xsl:sequence select="map {'source':$u,'target':.}"/>
        </xsl:for-each>
      </xsl:for-each>
    </xsl:variable>
    <xsl:variable name="omitted" as="map(*)*">
      <xsl:for-each select="$ids">
        <xsl:variable name="u" select="."/>
        <xsl:variable name="paths" select="g:paths($cover,$u)"/>
        <xsl:for-each select="$deps($u)[not(. = $cover($u))]">
          <xsl:variable name="v" select="."/>
          <xsl:if test="not(map:contains($paths,$v))">
            <xsl:sequence select="error(QName('urn:gutter','invalid-cover'),'omitted edge has no retained path')"/>
          </xsl:if>
          <xsl:sequence select="map {'source':$u,'target':$v,'witness':$paths($v)}"/>
        </xsl:for-each>
      </xsl:for-each>
    </xsl:variable>
    <xsl:sequence select="map {'retained':array{$retained},'omitted':array{$omitted}}"/>
  </xsl:function>


  <xsl:function name="g:component-index" as="map(xs:string,map(*))">
    <xsl:param name="plan" as="map(*)"/>
    <xsl:variable name="waves" as="map(xs:string,xs:integer)">
      <xsl:map>
        <xsl:for-each select="$plan?waves?*">
          <xsl:variable name="wave" select="xs:integer(?wave)"/>
          <xsl:for-each select="?components?*">
            <xsl:map-entry key="." select="$wave"/>
          </xsl:for-each>
        </xsl:for-each>
      </xsl:map>
    </xsl:variable>
    <xsl:map>
      <xsl:for-each select="$plan?components?*">
        <xsl:variable name="c" select="."/>
        <xsl:for-each select="?members?*">
          <xsl:map-entry key="." select="map {'component':$c?id,'members':$c?members,
            'wave':$waves($c?id)}"/>
        </xsl:for-each>
      </xsl:for-each>
    </xsl:map>
  </xsl:function>

  <xsl:function name="g:component-plan-delta" as="map(*)">
    <xsl:param name="before" as="map(*)"/>
    <xsl:param name="after" as="map(*)"/>
    <xsl:variable name="old" select="g:component-index($before)"/>
    <xsl:variable name="new" select="g:component-index($after)"/>
    <xsl:variable name="changes" as="map(*)*">
      <xsl:for-each select="sort(distinct-values((map:keys($old),map:keys($new))))">
        <xsl:variable name="doc" select="."/>
        <xsl:variable name="a" select="$old($doc)"/>
        <xsl:variable name="b" select="$new($doc)"/>
        <xsl:if test="not(deep-equal($a,$b))">
          <xsl:sequence select="map {'path':$doc,
            'state':if (empty($a)) then 'added' else if (empty($b)) then 'removed' else 'changed',
            'before':$a,'after':$b,
            'gained-members':array{$b?members?*[not(. = $a?members?*)]},
            'lost-members':array{$a?members?*[not(. = $b?members?*)]}}"/>
        </xsl:if>
      </xsl:for-each>
    </xsl:variable>
    <xsl:sequence select="map {'format':1,'kind':'document-component-plan-comparison',
      'baseline':$before,'current':$after,'document-changes':array{$changes}}"/>
  </xsl:function>

  <xsl:template name="compare-component-plans">
    <xsl:sequence select="g:component-plan-delta(
      g:component-plan(g:graph($baseline-corpus,$baseline-document-names)),
      g:component-plan(g:graph($corpus,$document-names)))"/>
  </xsl:template>

  <xsl:template name="component-plan">
    <xsl:sequence select="g:component-plan(g:graph($corpus,$document-names))"/>
  </xsl:template>

  <xsl:template name="dependency-graph">
    <xsl:sequence select="g:graph($corpus, $document-names)"/>
  </xsl:template>

  <xsl:function name="g:compare-corpora" as="map(*)">
    <xsl:param name="older" as="map(xs:string, document-node())"/>
    <xsl:param name="newer" as="map(xs:string, document-node())"/>
    <xsl:param name="older-names" as="map(xs:string, xs:string)"/>
    <xsl:param name="newer-names" as="map(xs:string, xs:string)"/>
    <!-- Path identity is explicit, not inferred from matching filenames or anchors. -->
    <xsl:variable name="documents" as="map(*)*">
      <xsl:for-each select="sort(distinct-values((map:keys($older), map:keys($newer))))">
        <xsl:variable name="path" select="."/>
        <xsl:variable name="baseline-file" select="$older($path)"/>
        <xsl:variable name="current-file" select="$newer($path)"/>
        <xsl:variable name="old" select="$baseline-file ! g:audit(., $older, $path, $older-names)?findings?*"/>
        <xsl:variable name="new" select="$current-file ! g:audit(., $newer, $path, $newer-names)?findings?*"/>
        <xsl:sequence select="map {
          'path': $path,
          'state': if (empty($baseline-file)) then 'added' else if (empty($current-file)) then 'removed' else 'retained',
          'report': g:compare($old, $new)
        }"/>
      </xsl:for-each>
    </xsl:variable>
    <xsl:sequence select="map {'format': 4, 'kind': 'corpus-comparison', 'documents': array {$documents}}"/>
  </xsl:function>

  <xsl:template name="compare-corpora">
    <xsl:sequence select="g:compare-corpora($baseline-corpus, $corpus,
      $baseline-document-names, $document-names)"/>
  </xsl:template>

  <!-- What-if edits affect only in-memory XML and only the selected DocBook
       declaration. All actual references remain unchanged. -->
  <xsl:mode name="g:rename" on-no-match="shallow-copy"/>
  <xsl:template match="db:*/@xml:id" mode="g:rename">
    <xsl:param name="old" as="xs:string" tunnel="yes"/>
    <xsl:param name="new" as="xs:string" tunnel="yes"/>
    <xsl:attribute name="xml:id" select="if (string(.) eq $old) then $new else string(.)"/>
  </xsl:template>

  <!-- A proposed edit is evidence, not an on-disk write. Only references that
       resolve to the exact selected declaration in the original corpus qualify. -->
  <xsl:function name="g:replace-token" as="xs:string">
    <xsl:param name="value" as="xs:string"/>
    <xsl:param name="old" as="xs:string"/>
    <xsl:param name="new" as="xs:string"/>
    <xsl:sequence select="string-join(analyze-string($value, '\S+')/* !
      (if (self::fn:match and string(.) eq $old) then $new else string(.)), '')"/>
  </xsl:function>

  <xsl:function name="g:edit" as="map(*)">
    <xsl:param name="attribute" as="attribute()"/>
    <xsl:param name="replacement" as="xs:string"/>
    <xsl:param name="kind" as="xs:string"/>
    <xsl:sequence select="map {'location':path($attribute), 'before':string($attribute),
      'after':$replacement, 'kind':$kind}"/>
  </xsl:function>

  <xsl:function name="g:rename-edits" as="map(*)*">
    <xsl:param name="source" as="xs:string"/>
    <xsl:param name="target-path" as="xs:string"/>
    <xsl:param name="anchor" as="element()"/>
    <xsl:param name="old" as="xs:string"/>
    <xsl:param name="new" as="xs:string"/>
    <xsl:variable name="document" select="$corpus($source)"/>
    <xsl:variable name="local" select="$source eq $target-path"/>
    <xsl:if test="$local">
      <xsl:sequence select="g:edit($anchor/@xml:id, $new, 'declaration')"/>
    </xsl:if>
    <xsl:for-each select="g:links($document,$source,$document-names)">
      <xsl:variable name="link" select="."/>
      <xsl:variable name="resolved-path" select="if (exists($link?target-document))
        then $link?target-path else ($link?target-path,$source)[1]"/>
      <xsl:if test="$link?target eq $old and $resolved-path eq $target-path
        and g:resolution($link,$document,$corpus)?state eq 'resolved'">
        <xsl:variable name="node" select="$link?node"/>
        <xsl:choose>
          <xsl:when test="$node[self::db:olink and not(@xlink:href)]">
            <xsl:sequence select="g:edit($node/@targetptr,$new,'navigation')"/>
          </xsl:when>
          <xsl:when test="$node/@linkend">
            <xsl:sequence select="g:edit($node/@linkend,g:replace-token(string($node/@linkend),$old,$new),'navigation')"/>
          </xsl:when>
          <xsl:otherwise>
            <xsl:sequence select="g:edit($node/@xlink:href,
              concat(substring-before(string($node/@xlink:href),'#'),'#',$new),'navigation')"/>
          </xsl:otherwise>
        </xsl:choose>
      </xsl:if>
    </xsl:for-each>
    <xsl:if test="$local">
      <!-- The same supported local label/typed reference predicates used by
           audit, additionally gated on the actual original anchor type. -->
      <xsl:variable name="labels" select="$document//db:xref/@endterm |
        $document//db:biblioref/@endterm |
        $document//db:link[@linkend and @endterm and not(@xlink:href)]
          [not(*) and normalize-space(.) eq '']/@endterm"/>
      <xsl:variable name="typed" as="attribute()*" select="(
        if ($anchor/self::db:co) then $document//db:coref/@linkend else (),
        if ($anchor/self::db:footnote) then $document//db:footnoteref/@linkend else (),
        if ($anchor/self::db:glossentry) then ($document//db:glosssee/@otherterm,
          $document//db:glossseealso/@otherterm,$document//db:firstterm/@linkend,
          $document//db:glossterm/@linkend) else (),
        if ($anchor/self::db:synopfragment) then $document//db:synopfragmentref/@linkend else (),
        if ($anchor/self::db:biblioentry or $anchor/self::db:bibliomixed)
          then $document//db:biblioref/@linkend else (),
        if ($anchor/self::db:indexterm[@class eq 'startofrange'])
          then $document//db:indexterm[@class eq 'endofrange'][. >> $anchor]/@startref else ()
      )"/>
      <xsl:for-each select="($labels,$typed)[normalize-space(.) eq $old]">
        <xsl:sequence select="g:edit(.,g:replace-token(string(.),$old,$new),'local-idref')"/>
      </xsl:for-each>
      <xsl:variable name="lists" select="($document//db:indexterm/@zone,
        if ($anchor/self::db:co or $anchor/self::db:area or $anchor/self::db:areaset)
          then $document//db:callout/@arearefs else ())"/>
      <xsl:for-each select="$lists[tokenize(normalize-space(.),'\s+') = $old]">
        <xsl:sequence select="g:edit(.,g:replace-token(string(.),$old,$new),'local-idrefs')"/>
      </xsl:for-each>
    </xsl:if>
  </xsl:function>

  <xsl:mode name="g:repair" on-no-match="shallow-copy"/>
  <xsl:template match="@*" mode="g:repair">
    <xsl:param name="edits" as="map(xs:string, xs:string)" tunnel="yes"/>
    <xsl:attribute name="{name(.)}" namespace="{namespace-uri(.)}"
      select="if (map:contains($edits,path(.))) then $edits(path(.)) else string(.)"/>
  </xsl:template>

  <xsl:function name="g:rename-plan" as="map(*)">
    <xsl:param name="document" as="document-node()"/>
    <xsl:param name="bare-corpus" as="map(xs:string, document-node())"/>
    <xsl:variable name="anchor" select="key('anchors',$rename-old,$document)"/>
    <xsl:variable name="edits" as="map(*)" select="map:merge(
      sort(map:keys($corpus)) ! map:entry(.,g:rename-edits(.,$rename-document,$anchor,$rename-old,$rename-new)))"/>
    <xsl:variable name="revised" as="map(xs:string, document-node())">
      <xsl:map>
        <xsl:for-each select="sort(map:keys($corpus))">
          <xsl:variable name="source" select="."/>
          <xsl:variable name="changes" as="map(xs:string,xs:string)" select="map:merge(
            $edits($source) ! map:entry(?location,?after), map {'duplicates':'reject'})"/>
          <xsl:variable name="new-document" as="document-node()">
            <xsl:document>
              <xsl:apply-templates select="$corpus($source)/node()" mode="g:repair">
                <xsl:with-param name="edits" select="$changes" tunnel="yes"/>
              </xsl:apply-templates>
            </xsl:document>
          </xsl:variable>
          <xsl:map-entry key="$source" select="$new-document"/>
        </xsl:for-each>
      </xsl:map>
    </xsl:variable>
    <xsl:sequence select="map {
      'format':1, 'kind':'anchor-rename-plan',
      'operation':map {'path':$rename-document,'old':$rename-old,'new':$rename-new},
      'edits':array {for $source in sort(map:keys($edits)) return
        $edits($source) ! map:put(.,'path',$source)},
      'bare-audit':g:compare-corpora($corpus,$bare-corpus,$document-names,$document-names),
      'planned-audit':g:compare-corpora($corpus,$revised,$document-names,$document-names),
      'planned-graph':g:graph-delta($corpus,$revised,$document-names,$document-names)
    }"/>
  </xsl:function>

  <xsl:template name="preview-anchor-rename">
    <xsl:variable name="doc" select="$corpus($rename-document)"/>
    <xsl:choose>
      <xsl:when test="empty($doc)">
        <xsl:sequence select="map {'kind':'invalid-anchor-rename', 'reason':'document is not listed'}"/>
      </xsl:when>
      <xsl:when test="not($rename-old castable as xs:NCName) or not($rename-new castable as xs:NCName)
        or matches($rename-old, '\s') or matches($rename-new, '\s') or $rename-old eq $rename-new">
        <xsl:sequence select="map {'kind':'invalid-anchor-rename', 'reason':'distinct bare NCNames required'}"/>
      </xsl:when>
      <xsl:when test="count(key('anchors', $rename-old, $doc)) ne 1">
        <xsl:sequence select="map {'kind':'invalid-anchor-rename', 'reason':'old anchor must be uniquely declared'}"/>
      </xsl:when>
      <xsl:when test="exists(key('anchors', $rename-new, $doc))">
        <xsl:sequence select="map {'kind':'invalid-anchor-rename', 'reason':'new anchor already declared'}"/>
      </xsl:when>
      <xsl:otherwise>
        <xsl:variable name="revised" as="document-node()">
          <xsl:document>
            <xsl:apply-templates select="$doc/node()" mode="g:rename">
              <xsl:with-param name="old" select="$rename-old" tunnel="yes"/>
              <xsl:with-param name="new" select="$rename-new" tunnel="yes"/>
            </xsl:apply-templates>
          </xsl:document>
        </xsl:variable>
        <xsl:variable name="new-corpus" select="map:put($corpus, $rename-document, $revised)"/>
        <xsl:sequence select="if ($plan-rename) then g:rename-plan($doc,$new-corpus) else map {
          'format': 1, 'kind': 'anchor-rename-preview',
          'operation': map {'path':$rename-document,'old':$rename-old,'new':$rename-new},
          'graph':g:graph-delta($corpus,$new-corpus,$document-names,$document-names),
          'audit':g:compare-corpora($corpus,$new-corpus,$document-names,$document-names)
        }"/>
      </xsl:otherwise>
    </xsl:choose>
  </xsl:template>

  <xsl:template match="/">
    <xsl:variable name="current" select="g:audit(., $corpus, $source-path, $document-names)"/>
    <xsl:sequence select="if (exists($baseline))
      then g:compare(g:audit($baseline, map {}, (), map {})?findings?*, $current?findings?*)
      else $current"/>
  </xsl:template>
</xsl:stylesheet>
