class SOICAnalyzer:
    def analyze_fundamentals(self, info):
        """
        Basic SOIC-inspired fundamental analysis.
        :param info: Dictionary from Yahoo Finance ticker.info
        :return: dict containing fundamental score and grade
        """
        roe = info.get("returnOnEquity", 0) or 0
        de = info.get("debtToEquity", 0) or 0
        pe = info.get("trailingPE", 0) or 0
        margins = info.get("profitMargins", 0) or 0

        score = 0
        if roe > 0.15:
            score += 20
        if de < 0.5:
            score += 20
        if margins > 0.1:
            score += 20
        if pe < 20:
            score += 20

        grade = "A" if score > 60 else "B" if score > 40 else "C"
        return {"fundamental_score": score, "grade": grade}
