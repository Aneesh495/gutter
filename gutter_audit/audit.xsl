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
  <xsl:param name="corpus" as="map(xs:string, document-node())" select="map {}"/>
  <xsl:param name="baseline-corpus" as="map(xs:string, document-node())" select="map {}"/>
  <xsl:param name="document-names" as="map(xs:string, xs:string)" select="map {}"/>
  <xsl:param name="baseline-document-names" as="map(xs:string, xs:string)" select="map {}"/>
  <xsl:param name="source-path" as="xs:string?" select="()"/>
  <xsl:param name="include-locations" as="xs:boolean" select="false()"/>
  <xsl:param name="include-baseline-state" as="xs:boolean" select="false()"/>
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
            <xsl:sequence select="if (empty($marks)) then 'missing-callout-area'
              else if (count($marks) gt 1) then 'ambiguous-callout-area'
              else if (not($marks[self::db:co or self::db:area or self::db:areaset]))
                then 'wrong-callout-area-kind'
              else ()"/>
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

  <xsl:function name="g:audit" as="map(*)">
    <xsl:param name="document" as="document-node()"/>
    <xsl:param name="corpus" as="map(xs:string, document-node())"/>
    <xsl:param name="source-path" as="xs:string?"/>
    <xsl:param name="names" as="map(xs:string, xs:string)"/>
    <xsl:variable name="anchors" select="$document//db:*[@xml:id]"/>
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
        <xsl:variable name="target-document" select="if (exists($path)) then $corpus($path)
          else if (exists($name)) then () else $document"/>
        <xsl:variable name="matches" select="if (exists($target-document))
          then count(key('anchors', $target, $target-document)) else 0"/>
        <xsl:if test="$matches ne 1">
          <xsl:variable name="finding" select="map {
            'code': if (exists($name) and empty($path)) then 'unmapped-document-name'
                    else if (empty($target-document)) then 'unlisted-document'
                    else if ($matches eq 0) then 'missing-target' else 'ambiguous-target',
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
          if (empty($matches)) then 'missing-callout-marker'
          else if (count($matches) gt 1) then 'ambiguous-callout-marker'
          else if (not($matches[self::db:co])) then 'wrong-callout-marker-kind'
          else ()"/>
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
          if (empty($matches)) then 'missing-footnote'
          else if (count($matches) gt 1) then 'ambiguous-footnote'
          else if (not($matches[self::db:footnote])) then 'wrong-footnote-kind'
          else ()"/>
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
          if (empty($matches)) then 'missing-glossary-target'
          else if (count($matches) gt 1) then 'ambiguous-glossary-target'
          else if (not($matches[self::db:glossentry])) then 'wrong-glossary-target-kind'
          else ()"/>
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
          if (empty($matches)) then 'missing-synopsis-fragment'
          else if (count($matches) gt 1) then 'ambiguous-synopsis-fragment'
          else if (not($matches[self::db:synopfragment])) then 'wrong-synopsis-fragment-kind'
          else ()"/>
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
          if (empty($matches)) then 'missing-bibliography-target'
          else if (count($matches) gt 1) then 'ambiguous-bibliography-target'
          else if (not($matches[self::db:biblioentry or self::db:bibliomixed])) then 'wrong-bibliography-target-kind'
          else ()"/>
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
      <xsl:for-each select="g:mark($new, g:counts($old))">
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
      'resolved': array { g:mark($old, g:counts($new))[not(?matched)]?finding }
    }"/>
  </xsl:function>

  <xsl:template name="compare-corpora">
    <!-- Path identity is explicit, not inferred from matching filenames or anchors. -->
    <xsl:variable name="documents" as="map(*)*">
      <xsl:for-each select="sort(distinct-values((map:keys($baseline-corpus), map:keys($corpus))))">
        <xsl:variable name="path" select="."/>
        <xsl:variable name="baseline-file" select="$baseline-corpus($path)"/>
        <xsl:variable name="current-file" select="$corpus($path)"/>
        <xsl:variable name="old" select="$baseline-file ! g:audit(., $baseline-corpus, $path, $baseline-document-names)?findings?*"/>
        <xsl:variable name="new" select="$current-file ! g:audit(., $corpus, $path, $document-names)?findings?*"/>
        <xsl:sequence select="map {
          'path': $path,
          'state': if (empty($baseline-file)) then 'added' else if (empty($current-file)) then 'removed' else 'retained',
          'report': g:compare($old, $new)
        }"/>
      </xsl:for-each>
    </xsl:variable>
    <xsl:sequence select="map {'format': 4, 'kind': 'corpus-comparison', 'documents': array {$documents}}"/>
  </xsl:template>

  <xsl:template match="/">
    <xsl:variable name="current" select="g:audit(., $corpus, $source-path, $document-names)"/>
    <xsl:sequence select="if (exists($baseline))
      then g:compare(g:audit($baseline, map {}, (), map {})?findings?*, $current?findings?*)
      else $current"/>
  </xsl:template>
</xsl:stylesheet>
