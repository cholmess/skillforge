# Time series forecasting: textbook notes

A time series is a sequence of observations ordered in time. Forecasting estimates future values from the past and from anything known about the future. Most retail series combine a level, a trend, one or more seasonal patterns and irregular noise.

## Baseline methods

The naive method forecasts the last observed value. The seasonal-naive method forecasts the value observed one season earlier, for example the same weekday of the previous week. The mean method forecasts the average of the history. These methods cost nothing and are the yardstick for anything more elaborate.

## Exponential smoothing

Simple exponential smoothing updates the level as a weighted average of the newest observation and the previous level. A smoothing parameter near one follows the data closely; a parameter near zero gives a stable level. Holt's method adds a trend component, and the Holt-Winters method adds a seasonal component that can be additive or multiplicative. Multiplicative seasonality suits series whose seasonal swings grow with the level.

## Decomposition

Classical decomposition splits a series into trend, seasonal and remainder components. With daily data there is often a weekly pattern and a yearly pattern. Fourier terms, pairs of sine and cosine functions of the day of the year, describe a smooth yearly pattern with few parameters.

## Regression with explanatory variables

A regression model relates the series to explanatory variables such as calendar effects or marketing activity. A log-linear model makes the effects multiplicative: each coefficient is a percentage change. Ordinary least squares solves the normal equations; a small ridge penalty stabilizes the solution when variables are correlated.

## Hierarchies and pooling

Series for single items are noisy. Pooling information across related series, such as items of the same group, gives more stable estimates of shared patterns, while each series keeps its own level.

## Accuracy measures

The mean absolute error averages the absolute errors. The mean absolute percentage error divides each error by the actual value and is undefined when the actual value is zero. The weighted absolute percentage error divides the sum of the absolute errors by the sum of the actual values, so it is defined for intermittent series and weights large series more. Bias is the mean signed error: a method can have low bias and still a high absolute error.

## Evaluating a method

Accuracy on the data used to fit a model overstates accuracy on new data. A holdout set gives an estimate of the error to expect. Rolling-origin evaluation repeats the exercise from several forecast origins and averages the results.

## Count data

Sales of slow-moving items are small counts with many zeros. The Poisson distribution has a variance equal to its mean; the negative binomial distribution allows a larger variance. For a count series the forecast that minimizes the squared error is the mean, and the forecast that minimizes the absolute error is the median.
